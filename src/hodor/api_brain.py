"""Hodor's model on the Claude API instead of the subscription (HODOR_BACKEND=api).

Same system prompt, same tools, same gate; only the transport differs. Credentials come
from the environment the Anthropic SDK reads: an `ant auth login` profile here (the CLI
removes ANTHROPIC_API_KEY so the subscription path never bills a key by accident).
Billed per token to the Console organization, so it stays opt-in.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any

import anthropic

# Private in claude-agent-sdk, but it is the converter the subscription path already uses
# for the same tool definitions; tests break loudly if it moves.
from claude_agent_sdk import _build_input_schema

MODEL = os.environ.get("HODOR_API_MODEL", "claude-haiku-5-5")
EFFORT = os.environ.get("HODOR_EFFORT", "low")
# With thinking off the model reasons in the reply itself, and every word of the reply is
# spoken: «Владелец просит сказать слово… это безобидная просьба», «Фраза адресована
# сессии, но без названия, поэтому спрашиваю». No wording of the prompt stopped it (24
# phrases, three runs each way). Adaptive thinking at low effort gives the reasoning a
# place of its own; simple turns skip it. HODOR_API_THINKING=disabled brings the old way.
THINKING = os.environ.get("HODOR_API_THINKING", "adaptive")
MAX_TOOL_ROUNDS = 8
# Messages kept across turns; older ones are dropped at a user turn boundary.
HISTORY = 40


def _result_text(out: dict[str, Any]) -> str:
    return "".join(c.get("text", "") for c in out.get("content", [])) or "(empty)"


def _error(text: str) -> dict[str, Any]:
    return {"is_error": True, "content": [{"type": "text", "text": text}]}


class ApiBrain:
    def __init__(self, system: str, tools: list[Any]):
        self.client = anthropic.AsyncAnthropic()
        self.system = system
        self.handlers = {t.name: t.handler for t in tools}
        # Tool inputs here are a few short fields, so eager input streaming buys nothing
        # and would move input validation onto us; it stays off.
        self.tools = [
            {"name": t.name, "description": t.description, "input_schema": _build_input_schema(t)}
            for t in tools
        ]
        self.messages: list[dict[str, Any]] = []

    async def think(self, text: str, speaker: Any) -> bool:
        """Run one owner turn, streaming text into `speaker`. False when the API failed."""
        start = len(self.messages)
        self.messages.append({"role": "user", "content": text})
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                async with self.client.messages.stream(
                    model=MODEL,
                    max_tokens=2048,  # thinking counts toward it
                    system=self.system,
                    tools=self.tools,
                    messages=self.messages,
                    thinking={"type": THINKING},
                    output_config={"effort": EFFORT},
                ) as stream:
                    async for ev in stream:
                        if ev.type == "text":
                            await speaker.text(ev.text)
                        elif ev.type == "content_block_start" and ev.content_block.type == "tool_use":
                            speaker.tool_started(ev.content_block.name)
                        elif ev.type == "content_block_stop":
                            await speaker.block_end()
                    msg = await stream.get_final_message()
                self.messages.append({"role": "assistant", "content": msg.content})
                uses = [b for b in msg.content if b.type == "tool_use"]
                if msg.stop_reason != "tool_use" or not uses:
                    break
                results = []
                for b in uses:
                    handler = self.handlers.get(b.name)
                    if handler is None or not isinstance(b.input, dict):
                        results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                                        "content": f"unknown tool or bad input: {b.name}"})
                        continue
                    # The subscription path's MCP layer turns a failing tool into an error
                    # result; here nothing did, and a call without a required field
                    # (KeyError) or to a session that had just closed (HerdrError) ended
                    # the turn with a traceback. The model gets the error and goes on.
                    try:
                        out = await handler(b.input)
                    except KeyError as e:
                        out = _error(f"missing required input: {e.args[0]}")
                    except Exception as e:  # noqa: BLE001 — whatever the tool met, the turn survives
                        out = _error(f"{type(e).__name__}: {e}"[:300])
                    results.append({"type": "tool_result", "tool_use_id": b.id,
                                    "is_error": bool(out.get("is_error")), "content": _result_text(out)})
                self.messages.append({"role": "user", "content": results})
        except asyncio.CancelledError:
            # The owner spoke over the answer: forget this turn, keep the history valid.
            del self.messages[start:]
            raise
        except anthropic.APIError as e:
            # Keep the history valid for the next turn: drop this turn entirely.
            del self.messages[start:]
            print(f"[api] {type(e).__name__}: {getattr(e, 'message', e)}", flush=True)
            return False
        self._forget_thinking(start)
        self._trim()
        return True

    def _forget_thinking(self, start: int) -> None:
        """A finished turn keeps its words and tool calls, not its thinking blocks. Inside
        the turn they went back with the tool results, as the API asks; kept longer they
        would be checked against everything before them, and the history here is trimmed
        from the front, which fails that check (a 400)."""
        for m in self.messages[start:]:
            if m["role"] != "assistant" or isinstance(m["content"], str):
                continue
            kept = [b for b in m["content"]
                    if (b.get("type") if isinstance(b, dict) else getattr(b, "type", None))
                    not in ("thinking", "redacted_thinking")]
            m["content"] = kept or [{"type": "text", "text": "[молчу]"}]

    def _trim(self) -> None:
        if len(self.messages) <= HISTORY:
            return
        cut = len(self.messages) - HISTORY
        while cut < len(self.messages) and not (
            self.messages[cut]["role"] == "user" and isinstance(self.messages[cut]["content"], str)
        ):
            cut += 1
        del self.messages[:cut]
