import asyncio

from hodor import announcer
from hodor.announcer import Announcer, phrase
from hodor.herdr import Session


def S(state, msg="готово, ждём твоего «да»", addr="t8", app="claude-code"):
    return Session(addr, "Zoria / 1", app, state, msg, "Эпик", "/x", "sp", "tb")


def test_phrases_name_the_session_only():
    assert phrase(S("done")) == "Zoria: готово."
    assert phrase(S("blocked", msg=None)) == "Zoria ждёт тебя."
    assert phrase(S("blocked", msg="approve Bash: python3 - <<'EOF' import sys")) == "Zoria ждёт подтверждения."
    assert phrase(S("working")) is None


def run(steps, settle=0.01):
    said = []

    async def say(t):
        said.append(t)

    async def main():
        announcer.SETTLE = settle
        a = Announcer(say)
        for item in steps:
            if isinstance(item, float):
                await asyncio.sleep(item)
            else:
                a.seen(item)
        await asyncio.sleep(settle * 5)

    asyncio.run(main())
    return said


def test_working_to_done_is_announced():
    assert run([S("working"), S("done")]) == ["Zoria: готово."]


def test_flicker_back_to_work_is_not():
    assert run([S("working"), S("done"), S("working")], settle=0.05) == []


def test_agent_exit_to_shell_is_ignored():
    assert run([S("working"), S(None, msg=None, app="zsh")]) == []


def test_same_message_not_repeated():
    said = run([S("working"), S("done"), 0.05, S("working"), S("done")])
    assert len(said) == 1
