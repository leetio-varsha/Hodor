import asyncio
import time

from hodor import core, focus, herdr
from hodor.core import Hodor
from hodor.focus import Focus, name_sessions, named, short_title
from hodor.gate import Level
from hodor.herdr import Session


def S(addr, where, title=None, state="done", app="claude-code"):
    return Session(addr, where, app, state, None, title, "/x", "sp", "tb", pid=None)


def fleet():
    ss = [
        S("t3t", "Polaris / 1", "Мастер-сессия: план дня 12-10", "working"),
        S("t6f", "Polaris / 2", "Сообщение от романа в личке"),
        S("t64", "Polaris / lanes 12-10", "search-lane-d"),
        S("t65", "Polaris / lanes 12-10", "search-lane-e"),
        S("t8", "Zoria / 1", "Эпик монетизации Zoria #1949"),
        S("t42", "Teachcraft / 1", "DS: хвосты ревью #283/#284 (подменю + forced colors)", "working"),
        S("t6d", "Home / test", "Список файлов в папке"),
        S("t44", "Home / 1", "Hodor: голосовой помощник"),
        S("t27", "Harbor / 1", None, None, app="zsh"),
    ]
    name_sessions(ss)
    return ss


def by(ss):
    return {s.address: s for s in ss}


def test_short_title():
    assert short_title("Сообщение от романа в личке") == "Сообщение от романа"
    assert short_title("DS: хвосты ревью #283/#284 (подменю + forced colors)") == "DS хвосты ревью"
    assert short_title("Мастер-сессия: план дня 12-10") == "Мастер-сессия план дня"
    assert short_title("Продолжить handoff для следующей") == "Продолжить handoff"


def test_each_session_of_a_crowded_space_has_its_own_name():
    n = {a: s.name for a, s in by(fleet()).items()}
    assert n["t8"] == "Zoria" and n["t42"] == "Teachcraft"       # alone in its space
    assert n["t6f"] == "Polaris, Сообщение от романа"            # the tab is a bare number
    assert n["t3t"] == "Polaris, Мастер-сессия план дня"
    assert n["t64"] == "Polaris, search-lane-d" and n["t65"] == "Polaris, search-lane-e"
    assert n["t6d"] == "Home, test"                               # the tab is a word of its own
    assert n["t27"] == "Harbor"                                   # a lone shell: its space
    assert len(set(n.values())) == len(n)


def test_named_by_the_owners_words():
    ss = fleet()
    assert named("Что там в Зории?", ss).address == "t8"
    assert named("Скажи тестовой сессии: напиши слово привет", ss).address == "t6d"
    assert named("Попросим сессию в сообщении Романа подготовить черновик", ss).address == "t6f"
    assert named("Что там в Поларисе у Романа?", ss).address == "t6f"
    assert named("Что там в Поларисе?", ss) is None             # five sessions there
    assert named("Скажи Зории: посмотри, как сделано в Teachcraft", ss) is None  # two spaces named
    assert named("Прочитай ответ", ss) is None
    assert named("Скажи ей продолжай", ss) is None
    assert named("Что в ривере?", ss) is None                    # a plain shell is no one to talk to
    # words of a title that are not in the spoken name single nothing out
    assert named("Удали все файлы в папке", ss) is None
    assert named("Что там с монетизацией?", ss) is None


def test_focus_goes_stale():
    f = Focus("t8", "Zoria")
    assert f.fresh()
    f.at = time.monotonic() - focus.FOCUS_SECONDS - 1
    assert not f.fresh()
    f.waiting = True  # it was sent something: kept until it answers
    assert f.fresh()


def hodor_with(ss, monkeypatch, note=""):
    said, sent = [], []

    async def say(t):
        said.append(t)

    async def sessions():
        return ss

    async def send(address, text, force=False):
        sent.append((address, text))
        return "{}"

    monkeypatch.setattr(herdr, "sessions", sessions)
    monkeypatch.setattr(herdr, "send", send)
    monkeypatch.setattr(core, "WINDOW_SECONDS", 0.01)
    monkeypatch.setattr(core, "VOICE_NOTE", note)
    h = Hodor(say)
    tools = {t.name: t.handler for t in h._tools()}
    return h, tools, said, sent


def test_a_send_outside_the_focus_asks_and_names_the_session(monkeypatch):
    ss = fleet()
    h, tools, said, sent = hodor_with(ss, monkeypatch)

    async def main():
        await tools["send_to_session"]({"address": "t6f", "text": "подготовь черновик"})
        assert h.pending.level == Level.ASK and h.pending.where == "Polaris, Сообщение от романа"
        await h._announce_pending()
        assert "Polaris, Сообщение от романа" in said[-1] and "«да»" in said[-1]
        await h.hear("да", voice="short")
        assert sent == [("t6f", "подготовь черновик")]
        # what he confirmed by name is now what he talks with, until it answers
        assert h.focus.address == "t6f" and h.focus.waiting

        h._voice_sure = True  # (the next phrase is a whole one, in his voice)
        h._refocus("Скажи ей: зачитай черновик", ss)
        assert h._candidate is None and h._ongoing
        await tools["send_to_session"]({"address": "t6f", "text": "зачитай черновик"})
        assert h.pending.level == Level.WINDOW
        # mid-dialogue the read-back is short, and still names the session
        assert h.pending.readback() == "В Polaris, Сообщение от романа: «зачитай черновик»."
        await tools["send_to_session"]({"address": "t3t", "text": "продолжай"})
        assert h.pending.level == Level.ASK  # a neighbour in the same space is not the focus

    asyncio.run(main())


def test_owner_words_move_the_focus_and_the_model_cannot(monkeypatch):
    ss = fleet()
    h, tools, said, sent = hodor_with(ss, monkeypatch)

    def heard(text, acted=False, fleet_now=ss):
        h._refocus(text, fleet_now)
        h._settle_focus(acted)

    heard("Что там в Зории?")                    # a question naming a session: now about it
    assert h.focus.address == "t8"
    heard("Прочитай")                            # no name: stays
    assert h.focus.address == "t8"
    h.note_announced(by(ss)["t6f"])
    heard("Прочитай, что она ответила")          # right after an announcement: that session
    assert h.focus.address == "t6f"
    h.note_announced(by(ss)["t64"])
    heard("Что там в Зории?")                    # a name beats the announcement
    assert h.focus.address == "t8"
    heard("Скажи ей: посмотри, как сделано у Романа в Поларисе")  # «ей»: the focus stays
    assert h.focus.address == "t8"
    heard("Скажи сессии про Романа: продолжай", acted=True)  # a send moves it when it goes out
    assert h.focus.address == "t8"
    heard("ещё вопрос", fleet_now=[s for s in ss if s.address != "t8"])  # the session closed
    assert h.focus is None


def test_a_send_needs_code_and_model_to_agree_on_a_named_session(monkeypatch):
    ss = fleet()
    h, tools, said, sent = hodor_with(ss, monkeypatch)

    async def main():
        h.focus = Focus("t8", "Zoria")
        # The words name the Roman session and the model sends there: the window is enough.
        h._refocus("Скажи сессии про Романа: подготовь черновик", ss)
        await tools["send_to_session"]({"address": "t6f", "text": "подготовь черновик"})
        assert h.pending.level == Level.WINDOW and not h.pending.brief
        # The words name the Roman session, the model sends to the focus: ask.
        await tools["send_to_session"]({"address": "t8", "text": "подготовь черновик"})
        assert h.pending.level == Level.ASK
        # The words name no one and the model picks a session that is not the focus: ask.
        h._refocus("Скажи сессии: продолжай", ss)
        await tools["send_to_session"]({"address": "t3t", "text": "продолжай"})
        assert h.pending.level == Level.ASK
        await tools["send_to_session"]({"address": "t8", "text": "продолжай"})
        assert h.pending.level == Level.WINDOW and h.pending.brief

    asyncio.run(main())


def test_report_reads_a_short_reply_and_retells_a_long_one(monkeypatch, tmp_path):
    ss = fleet()
    h, tools, said, sent = hodor_with(ss, monkeypatch)
    s = by(ss)["t6f"]
    s.pid = 1
    reply = {"text": "Готово. Черновик ниже.\n\n```\nРоман, привіт!\n```"}
    monkeypatch.setattr(core.transcript, "transcript_for", lambda pid: tmp_path)
    monkeypatch.setattr(core.transcript, "last_reply", lambda path: reply["text"])
    asked = []

    async def think(text, queued=None, event=False):
        asked.append((text, event))

    monkeypatch.setattr(h, "_think", think)
    h.focus = Focus("t6f", s.name, waiting=True)
    asyncio.run(h.report(s))
    assert said == ["Polaris, Сообщение от романа:", "Готово.", "Черновик ниже.", "Роман, привіт!"]
    assert not h.focus.waiting and not asked

    reply["text"] = "Длинный ответ. " * 60
    asyncio.run(h.report(s))
    assert len(asked) == 1 and asked[0][1] is True and "Длинный ответ" in asked[0][0]


def test_sandbox_hides_and_refuses_everything_else(monkeypatch):
    monkeypatch.setattr(herdr, "ONLY", {"t6d"})

    async def main():
        for call in (herdr.get("t8"), herdr.read("t8"), herdr.send("t8", "x"), herdr.show("t8")):
            try:
                await call
            except herdr.HerdrError as e:
                assert "sandbox" in str(e)
            else:
                raise AssertionError("reached a session outside the sandbox")

    asyncio.run(main())
    assert herdr._allowed("t6d") and not herdr._allowed("t8")


def test_room_talk_is_not_for_hodor():
    from hodor.focus import for_hodor

    ss = fleet()
    olga = Focus("t8", "Zoria")
    for said in ("Так, а что там у нас сегодня было по программе, не знаешь? Э-э-э, «Жемлёжа», да?",
                 "М-м-м, ага. И сколько упражнений?", "Пойдём обедать через десять минут."):
        assert not for_hodor(said, ss, olga), said
    for said in ("Скажи ей сделать короче в одну строку.", "Что она ответила?", "Прочитай целиком.",
                 "Кто меня ждёт?", "Что там в Зории?", "А что у мастер-сессии?", "Попросим сессию подготовить черновик",
                 "Что там у неё?"):
        assert for_hodor(said, ss, olga), said
    assert not for_hodor("Что там у неё?", ss, None)  # no one in focus to point at


def test_the_voice_note_goes_once_per_conversation(monkeypatch):
    ss = fleet()
    note = "(на голосовой связи)"
    h, tools, said, sent = hodor_with(ss, monkeypatch, note=note)

    async def main():
        a = next(s for s in ss if s.address == "t6f")
        b = next(s for s in ss if s.is_agent and s.address != "t6f")
        await h._send(a, "подготовь черновик", force=False)
        assert sent[-1] == ("t6f", f"подготовь черновик {note}")
        assert h.focus.address == "t6f" and h.focus.waiting and h.focus.noted
        # the conversation goes on: its next phrases go as said
        await h._send(a, "сделай короче", force=False)
        assert sent[-1] == ("t6f", "сделай короче")
        # another session, then back: each conversation begins with the note
        await h._send(b, "что с тестами", force=False)
        assert sent[-1] == (b.address, f"что с тестами {note}")
        await h._send(a, "продолжай", force=False)
        assert sent[-1] == ("t6f", f"продолжай {note}")
        # the focus went stale and he came back by asking about it, not by sending
        h.focus = None
        h._set_focus("t6f", a.name, "named")
        await h._send(a, "ещё короче", force=False)
        assert sent[-1] == ("t6f", f"ещё короче {note}")

    asyncio.run(main())


def test_the_voice_note_is_not_for_a_blocked_agent_or_a_shell(monkeypatch):
    ss = fleet()
    note = "(на голосовой связи)"
    h, tools, said, sent = hodor_with(ss, monkeypatch, note=note)

    async def main():
        a = next(s for s in ss if s.address == "t6f")
        # an answer to its permission question must arrive as said
        await h._send(a, "да", force=True)
        assert sent[-1] == ("t6f", "да") and not h.focus.noted
        # so the note is still owed
        await h._send(a, "теперь напиши тесты", force=False)
        assert sent[-1] == ("t6f", f"теперь напиши тесты {note}")
        shell = next(s for s in ss if not s.is_agent)
        await h._send(shell, "ls", force=False)
        assert sent[-1] == (shell.address, "ls")

    asyncio.run(main())


def test_the_read_back_leaves_the_note_out(monkeypatch):
    ss = fleet()
    h, tools, said, sent = hodor_with(ss, monkeypatch, note="(на голосовой связи)")

    async def main():
        await tools["send_to_session"]({"address": "t6f", "text": "подготовь черновик"})
        assert "голосовой" not in said[-1]
        await h.hear("да", voice="short")
        assert sent == [("t6f", "подготовь черновик (на голосовой связи)")]
        assert "голосовой" not in " ".join(said) and "голосовой" not in h._gate_note

    asyncio.run(main())


def test_hodors_own_name_names_no_session():
    ss = [Session("t1", "Home / 1", "claude-code", "working", None, "Hodor голосовой ассистент", None, "sp1", "tb1"),
          Session("t2", "Home / 2", "claude-code", "done", None, "Письмо Роману", None, "sp1", "tb2")]
    name_sessions(ss)
    assert named("Окей, слушай, Ходора, подскажи", ss) is None
    assert named("Ходор, что там в письме Роману?", ss).address == "t2"
    assert named("Что там в письме Роману, Ходор?", ss).address == "t2"
    # said as a session's name, it names it
    assert named("Эй, Ходор, там в Home сессию про Ходор", ss).address == "t1"
    assert named("Напиши в сессию Ходор", ss).address == "t1"
    # its other words still name it
    assert named("Что там в голосовом ассистенте?", ss).address == "t1"


def test_a_request_by_its_own_words():
    from hodor.focus import asks_hodor

    f = Focus("t8", "Zoria")
    assert asks_hodor("Скажи ей сделать короче", f)
    assert asks_hodor("Ходор, ты тут?", None)
    assert asks_hodor("Что она ответила?", None)
    assert asks_hodor("А что там у неё?", f) and not asks_hodor("А что там у неё?", None)
    assert not asks_hodor("Да там вчера по программе было несколько упражнений", f)
    assert not asks_hodor("Какая сегодня погода?", None)


def test_the_focus_is_kept_over_a_restart(monkeypatch):
    ss = fleet()
    h, tools, said, sent = hodor_with(ss, monkeypatch, note="(на голосовой связи)")
    h.restore_focus("t6f", "Polaris, Сообщение от романа", noted=True, waiting=True)

    async def main():
        f = h.current_focus()
        assert f.address == "t6f" and f.noted and f.waiting
        # the conversation goes on: no note again, no «да» asked for
        a = next(s for s in ss if s.address == "t6f")
        await h._send(a, "сделай короче", force=False)
        assert sent[-1] == ("t6f", "сделай короче")

    asyncio.run(main())


def test_a_thought_dictated_in_pieces_stays_with_hodor():
    from hodor.focus import going_on

    # he goes on while Hodor is still thinking about the first piece
    assert going_on(100.0, busy=True, last_phrase=10.0, speech_end=0.0)
    # the next piece a few seconds after the last one
    assert going_on(105.0, busy=False, last_phrase=100.0, speech_end=0.0)
    # a new wording right after Hodor's «Ладно, не отправляю»
    assert going_on(125.0, busy=False, last_phrase=100.0, speech_end=120.0)
    # he began while Hodor was still speaking
    assert going_on(118.0, busy=False, last_phrase=100.0, speech_end=120.0)
    # a while after the answer: room talk again
    assert not going_on(131.0, busy=False, last_phrase=100.0, speech_end=120.0)
    # an announcement long after the last exchange opens nothing
    assert not going_on(302.0, busy=False, last_phrase=100.0, speech_end=300.0)
    # nothing said to Hodor yet
    assert not going_on(5.0, busy=False, last_phrase=float("-inf"), speech_end=0.0)
