import asyncio

from hodor.core import Hodor
from hodor.gate import Level, Pending


def setup(level):
    said, sent = [], []

    async def say(t):
        said.append(t)

    h = Hodor(say)

    async def act():
        sent.append(1)
        return "ok"

    h._queue(Pending("t1", "Zoria", "продолжай", level, "test"), act)
    return h, said, sent


def run(coro):
    return asyncio.run(coro)


def test_short_yes_answers_ask():
    h, said, sent = setup(Level.ASK)
    run(h.hear("да", voice="short"))
    assert sent == [1]


def test_short_yes_cannot_confirm_code_word():
    h, said, sent = setup(Level.CODE_WORD)
    run(h.hear("подтверждаю", voice="short"))
    assert sent == [] and h.pending is not None and "целиком" in said[-1]


def test_short_no_cancels_from_anyone():
    h, said, sent = setup(Level.CODE_WORD)
    run(h.hear("стоп", voice="short"))
    assert sent == [] and h.pending is None


def test_unsure_voice_cannot_confirm_code_word():
    h, said, sent = setup(Level.CODE_WORD)
    run(h.hear("подтверждаю, отправляй", voice="unsure"))
    assert sent == [] and h.pending is not None


def test_sure_voice_confirms_code_word():
    h, said, sent = setup(Level.CODE_WORD)
    run(h.hear("подтверждаю, отправляй", voice="owner"))
    assert sent == [1]


def test_short_without_question_is_ignored():
    said = []

    async def say(t):
        said.append(t)

    h = Hodor(say)
    run(h.hear("да", voice="short"))  # would need Claude if it went further
    assert said == []


def test_window_opens_after_the_read_back_was_heard(monkeypatch):
    import hodor.core as core

    monkeypatch.setattr(core, "WINDOW_SECONDS", 0.05)
    h, said, sent = setup(Level.WINDOW)
    heard = asyncio.Event()

    async def scenario():
        h.spoken = heard.wait
        await h._announce_pending()
        await asyncio.sleep(0.2)  # far longer than the window: the read-back is still playing
        assert sent == []
        heard.set()
        await asyncio.sleep(0.2)
        assert sent == [1]

    run(scenario())


def test_yes_during_the_window_sends_now():
    for voice in ("owner", "short"):
        h, said, sent = setup(Level.WINDOW)
        run(h.hear("да", voice=voice))
        assert sent == [1] and h.pending is None


def test_gate_state_is_told_to_the_model():
    h, said, sent = setup(Level.ASK)
    assert "ждёт: «продолжай» в Zoria (ждёт «да» или «нет»)" == h._gate_state()
    run(h.hear("да", voice="short"))
    assert h._gate_state() == "ничего не ждёт; последнее: отправлено: «продолжай» в Zoria"
    h, said, sent = setup(Level.CODE_WORD)
    run(h.hear("нет", voice="short"))
    assert "отменено владельцем" in h._gate_state() and sent == []


def _speaker():
    import asyncio

    from hodor.core import Speaker

    said: list[str] = []

    async def say(t):
        said.append(t)

    return Speaker(say), said, asyncio.run, (lambda: False)


def test_what_the_model_says_before_a_tool_call_is_not_spoken():
    sp, said, run, no = _speaker()

    async def main():
        await sp.text("Сейчас посмотрю, что там у Зории.")
        await sp.block_end()
        assert said == []                      # waiting for what follows
        sp.tool_started("mcp__hodor__read_session")
        await sp.block_end()
        await sp.text("Zoria ждёт твоего решения по релизу. ")
        await sp.text("Остальные работают.")
        assert said == ["Zoria ждёт твоего решения по релизу."]  # released when a second began
        await sp.finish(no)
        assert said == ["Zoria ждёт твоего решения по релизу.", "Остальные работают."]

    run(main())


def test_a_one_sentence_answer_is_spoken_at_the_end():
    sp, said, run, no = _speaker()

    async def main():
        await sp.text("Да, я")
        await sp.text(" здесь.")
        await sp.block_end()
        assert said == []
        await sp.finish(no)
        assert said == ["Да, я здесь."]

    run(main())


def test_a_long_answer_still_streams():
    sp, said, run, no = _speaker()

    async def main():
        await sp.text("Первая фраза. Вто")
        assert said == ["Первая фраза."]       # the second has begun: no reason to wait
        await sp.text("рая фраза. Третья")
        assert said == ["Первая фраза.", "Вторая фраза."]
        await sp.finish(no)
        assert said[-1] == "Третья"

    run(main())


def test_the_silence_marker_and_asides_are_never_spoken():
    for reply in ("[молчу]", "[пустой ответ]", " [молчу] "):
        sp, said, run, no = _speaker()

        async def main():
            await sp.text(reply)
            await sp.block_end()
            await sp.finish(no)

        run(main())
        assert said == [], reply
    sp, said, run, no = _speaker()

    async def main():
        await sp.text("Ничего не ждёт [отправка]. Команду надо повторить.")
        await sp.finish(no)

    run(main())
    assert said == ["Ничего не ждёт.", "Команду надо повторить."]


def test_text_before_an_acting_tool_is_dropped_and_the_rest_muted():
    sp, said, run, no = _speaker()

    async def main():
        await sp.text("Передаю Зории просьбу смержить пулл-реквест.")
        await sp.block_end()
        sp.tool_started("send_to_session")
        await sp.block_end()
        await sp.text("Готово, отправил.")
        await sp.finish(lambda: True)

    run(main())
    assert said == []
