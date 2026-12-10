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
    run(h.hear("подтверждаю, отправляй", voice="yuri"))
    assert sent == [1]


def test_short_without_question_is_ignored():
    said = []

    async def say(t):
        said.append(t)

    h = Hodor(say)
    run(h.hear("да", voice="short"))  # would need Claude if it went further
    assert said == []
