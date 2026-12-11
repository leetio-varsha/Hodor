from hodor.api_brain import HISTORY, ApiBrain


def test_trim_cuts_at_a_user_turn():
    b = ApiBrain.__new__(ApiBrain)
    b.messages = []
    for i in range(HISTORY):
        b.messages += [
            {"role": "user", "content": f"q{i}"},
            {"role": "assistant", "content": [{"type": "tool_use"}]},
            {"role": "user", "content": [{"type": "tool_result"}]},
        ]
    b._trim()
    assert len(b.messages) <= HISTORY
    assert b.messages[0]["role"] == "user" and isinstance(b.messages[0]["content"], str)


import asyncio
from types import SimpleNamespace as NS


class _Stream:
    def __init__(self, msg):
        self.msg = msg

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def __aiter__(self):
        for b in self.msg.content:
            if b.type == "text":
                yield NS(type="text", text=b.text)
            elif b.type == "tool_use":
                yield NS(type="content_block_start", content_block=b)
            yield NS(type="content_block_stop")

    async def get_final_message(self):
        return self.msg


def _brain(replies, handlers):
    b = ApiBrain.__new__(ApiBrain)
    b.system, b.tools, b.handlers, b.messages = "", [], handlers, []
    it = iter(replies)
    b.client = NS(messages=NS(stream=lambda **kw: _Stream(next(it))))
    return b


class _Ear:
    def __init__(self):
        self.said = []

    async def text(self, t):
        self.said.append(t)

    def tool_started(self, name):
        pass

    async def block_end(self):
        pass


def test_a_failing_tool_is_an_error_for_the_model_not_the_end_of_the_turn():
    async def no_address(args):
        return {"content": [{"type": "text", "text": args["address"]}]}

    async def gone(args):
        raise RuntimeError("no terminal x8")

    b = _brain([
        NS(stop_reason="tool_use", content=[NS(type="tool_use", id="1", name="send", input={"text": "x"}),
                                             NS(type="tool_use", id="2", name="read", input={"address": "x8"})]),
        NS(stop_reason="end_turn", content=[NS(type="text", text="Не получилось.")]),
    ], {"send": no_address, "read": gone})
    ear = _Ear()
    assert asyncio.run(b.think("скажи ей", ear)) is True
    results = b.messages[2]["content"]
    assert [r["is_error"] for r in results] == [True, True]
    assert "address" in results[0]["content"] and "no terminal x8" in results[1]["content"]
    assert ear.said == ["Не получилось."]


def test_a_finished_turn_keeps_no_thinking_blocks():
    async def read(args):
        return {"content": [{"type": "text", "text": "screen"}]}

    b = _brain([
        NS(stop_reason="tool_use", content=[NS(type="thinking", thinking="", signature="s"),
                                             NS(type="tool_use", id="1", name="read", input={"address": "t8"})]),
        NS(stop_reason="end_turn", content=[NS(type="thinking", thinking="", signature="s")]),
    ], {"read": read})
    assert asyncio.run(b.think("что там", _Ear())) is True
    kinds = [[(x.get("type") if isinstance(x, dict) else x.type) for x in m["content"]]
             for m in b.messages if m["role"] == "assistant"]
    # the tool call stays; a reply that was only thinking becomes the silence marker
    assert kinds == [["tool_use"], ["text"]]
    assert b.messages[-1]["content"] == [{"type": "text", "text": "[молчу]"}]
