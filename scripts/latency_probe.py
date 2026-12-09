"""How fast does Claude answer through the Agent SDK on the Claude subscription?

Runs one persistent session (as Hodor will) and times a few short spoken-style turns:
time to first text token and to the end of the turn. No tools, no settings files, a short
system prompt: the floor Hodor's brain can reach. Usage: uv run scripts/latency_probe.py [model]
"""
import asyncio, os, sys, time

from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, ResultMessage, StreamEvent

if os.environ.get("ANTHROPIC_API_KEY"):
    sys.exit("ANTHROPIC_API_KEY is set: the SDK would bill the API, not the subscription. Unset it.")

MODEL = sys.argv[1] if len(sys.argv) > 1 else "haiku"
TURNS = [
    "Привет, Ходор. Ты меня слышишь?",
    "Скажи одним предложением, сколько будет семь умножить на восемь.",
    "Ответь коротко: что важнее при голосовом управлении, скорость или точность?",
    "Спасибо, на сегодня всё.",
]

async def main() -> None:
    opts = ClaudeAgentOptions(
        model=MODEL,
        tools=[],
        setting_sources=[],
        system_prompt="Ты Ходор, голосовой помощник. Отвечай по-русски, одной-двумя короткими фразами, без markdown.",
        include_partial_messages=True,
        max_turns=1,
        effort=os.environ.get("HODOR_EFFORT") or None,
    )
    t0 = time.perf_counter()
    async with ClaudeSDKClient(options=opts) as client:
        print(f"connect: {time.perf_counter() - t0:.2f}s  model={MODEL}")
        for prompt in TURNS:
            t = time.perf_counter()
            first = None
            text = ""
            await client.query(prompt)
            async for msg in client.receive_response():
                if isinstance(msg, StreamEvent):
                    ev = msg.event
                    if ev.get("type") == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                        first = first or time.perf_counter() - t
                elif isinstance(msg, AssistantMessage):
                    text += "".join(getattr(b, "text", "") for b in msg.content)
                elif isinstance(msg, ResultMessage):
                    total = time.perf_counter() - t
                    api = msg.duration_api_ms / 1000
                    models = ",".join((msg.model_usage or {}).keys())
                    print(f"[{models}] first token {first or float('nan'):.2f}s | turn {total:.2f}s | api {api:.2f}s | {text.strip()[:70]}")

asyncio.run(main())
