import asyncio

from claude_agent_sdk import ResultMessage, StreamEvent

from hodor import core
from hodor.core import Hodor, split_sentences


def test_split_sentences():
    assert split_sentences("Работают две. Одна ждёт") == (["Работают две."], "Одна ждёт")
    assert split_sentences("Готово!") == ([], "Готово!")


def _ev(event):
    return StreamEvent(uuid="u", session_id="s", event=event)


def _delta(text):
    return _ev({"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}})


def _result():
    return ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                         num_turns=1, session_id="s")


class FakeClient:
    def __init__(self, msgs):
        self.msgs = msgs

    async def query(self, _text):
        pass

    async def receive_response(self):
        for m in self.msgs:
            yield m


def _run(msgs, monkeypatch):
    said = []

    async def say(s):
        said.append(s)

    async def no_sessions():
        return []

    monkeypatch.setattr(core.herdr, "sessions", no_sessions)
    h = Hodor(say)
    h._client = FakeClient(msgs)
    asyncio.run(h._think("какие сессии?"))
    return said


def test_speaks_first_sentence_before_the_rest(monkeypatch):
    said = _run([_delta("Работают две. "), _delta("Зория ждёт"), _delta(" тебя."), _result()], monkeypatch)
    assert said == ["Работают две.", "Зория ждёт тебя."]


def test_acting_tool_mutes_the_rest(monkeypatch):
    msgs = [
        _ev({"type": "content_block_start", "content_block": {"type": "tool_use", "name": "mcp__hodor__send_to_session"}}),
        _delta("Отправил. "),
        _delta("Готово."),
        _result(),
    ]
    assert _run(msgs, monkeypatch) == []


class InterruptibleClient(FakeClient):
    def __init__(self, msgs):
        super().__init__(msgs)
        self.interrupted = False

    async def interrupt(self):
        self.interrupted = True


def test_interrupt_drains_the_cancelled_turn():
    h = Hodor(lambda s: None)
    h._client = InterruptibleClient([_delta("старый ответ. "), _result()])
    h._busy = True
    asyncio.run(h.interrupt())
    assert h._client.interrupted and not h._busy


def test_interrupt_is_a_no_op_when_idle():
    h = Hodor(lambda s: None)
    h._client = InterruptibleClient([])
    asyncio.run(h.interrupt())
    assert not h._client.interrupted
