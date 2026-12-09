"""Hodor's conversation loop, independent of voice: text in, text out.

`Hodor.hear(text)` takes what the user said. A pending action is answered by the gate from
the user's own words first; anything else goes to Claude (Agent SDK, Claude subscription)
with the Herdr tools. Whatever Hodor says goes through `say`, so the same core serves a
text console now and a voice pipeline later.
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    create_sdk_mcp_server,
    tool,
)

from . import herdr
from .gate import WINDOW_SECONDS, Level, Pending, answer, assess

MODEL = os.environ.get("HODOR_MODEL", "haiku")
EFFORT = os.environ.get("HODOR_EFFORT", "low")
# What a new agent session runs (the personal account's Claude Code, as Yuri starts it).
AGENT_ARGV = ["zsh", "-ic", os.environ.get("HODOR_AGENT_CMD", "minion")]

SYSTEM = """Ты Ходор, голосовой помощник Юрия. Он управляет через тебя сессиями агентов (Claude Code, Kimi) в приложении Herdr. Ты мужского рода: «понял», «нашёл», «сделал». Обращайся на «ты», без имени.
Микрофон слышит и комнату: если фраза явно обращена не к тебе (разговор с другими людьми, обрывок, бессмыслица), ответь пустой строкой и ничего не делай.
Ты говоришь голосом, поэтому:
- отвечай по-русски, коротко, одной-тремя фразами, без markdown, списков, кода и путей к файлам;
- называй сессии по спейсу и задаче («Зория, монетизация»), а не по адресу t8; не произноси команды, пути и адреса символами;
- про состояние сессий: сначала кто ждёт Юрия и чего, потом одной фразой, сколько работает; не перечисляй все сессии, если не просят;
- числа и статусы говори словами, как человек.

Инструменты:
- list_sessions: что делают все сессии. Вызывай, когда спрашивают о состоянии или когда нужно понять, о какой сессии речь.
- read_session: экран и недавний вывод одной сессии. Чтобы пересказать, что агент сделал или о чём спрашивает. Пересказывай суть, не зачитывай.
- send_to_session: отправить текст в сессию, как если бы Юрий его напечатал. В сессию агента передавай слова Юрия как есть (verbatim=true): агент сам поймёт, что делать. Никогда не подменяй просьбу Юрия своей командой или «безопасной проверкой» вместо неё; если сомневаешься — спроси. Только для простого терминала (zsh) можно сформулировать команду оболочки, и тогда verbatim=false. Если ты переформулировал — verbatim=false. Если не уверен, какая сессия — ambiguous=true, а лучше сначала переспроси. Если не уверен, что правильно расслышал — unsure=true. Если действие кажется опасным, а правила могли его не заметить — care=3.
- show_session: показать сессию на экране.
- open_session: новая вкладка; с task — запускает агента с этой задачей.

Отправку подтверждает не модель, а код Ходора: после send_to_session или open_session с задачей ничего не обещай и не говори «отправил». Код сам зачитает, что уйдёт, и спросит подтверждение, если нужно. Твой ответ после такого вызова — пустой или одно короткое слово.

Никогда не выдумывай статус сессии: только из инструментов."""


def _text(s: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": s}]}


class Hodor:
    def __init__(self, say: Callable[[str], Awaitable[None]]):
        self.say = say
        self.pending: Pending | None = None
        self._action: Callable[[], Awaitable[str]] | None = None
        self._window: asyncio.Task | None = None
        self._client: ClaudeSDKClient | None = None

    # ---- tools -------------------------------------------------------------------------

    def _tools(self):
        @tool("list_sessions", "All live Herdr sessions: address, space / tab, app, status, title, the agent's own status line.", {})
        async def list_sessions(_args):
            ss = await herdr.sessions()
            ss.sort(key=lambda s: (not s.is_agent, s.where))
            return _text("\n".join(s.line() for s in ss) or "no sessions")

        @tool("read_session", "The screen and recent output of one session.",
              {"address": Annotated[str, "hc address, e.g. t8"], "lines": Annotated[int, "how many lines, 20-300"]})
        async def read_session(args):
            out = await herdr.read(args["address"], int(args.get("lines") or 80))
            return _text(out[-8000:])

        @tool("send_to_session", "Type text into a session and press Enter. Goes through Hodor's confirmation gate.",
              {"address": str, "text": str,
               "verbatim": Annotated[bool, "the text is what Yuri said, not your rephrasing"],
               "ambiguous": Annotated[bool, "more than one session could be meant"],
               "unsure": Annotated[bool, "unsure you heard Yuri right"],
               "care": Annotated[int, "0-3: ask for a higher confirmation level than the rules give"]})
        async def send_to_session(args):
            ss = {s.address: s for s in await herdr.sessions()}
            s = ss.get(args["address"])
            if s is None:
                return {**_text(f"no live session {args['address']}"), "is_error": True}
            text = args["text"].strip()
            level, reason = assess(text, target_state=s.state, ambiguous=bool(args.get("ambiguous")),
                                   verbatim=args.get("verbatim", True) is not False,
                                   unsure=bool(args.get("unsure")), hint=int(args.get("care") or 0))
            force = s.state == "blocked"
            self._queue(Pending(s.address, s.space, text, level, reason, force=force),
                        lambda: herdr.send(s.address, text, force=force))
            return _text(f"Queued at level {int(level)} ({reason}). Hodor reads it back and handles the confirmation. Say nothing more.")

        @tool("show_session", "Bring a session to the front in Herdr.", {"address": str})
        async def show_session(args):
            await herdr.show(args["address"])
            return _text("shown")

        @tool("open_session", "Open a new tab. With task: start an agent there with that first message (goes through the gate).",
              {"space": Annotated[str, "space name to open it in, or empty for the shown one"],
               "folder": Annotated[str, "working folder, or empty"],
               "task": Annotated[str, "first message for a new agent, or empty for a plain shell"]})
        async def open_session(args):
            ss = await herdr.sessions()
            space = (args.get("space") or "").strip().lower()
            space_id = next((s.space_id for s in ss if s.space.lower() == space), None) if space else None
            folder = (args.get("folder") or "").strip() or None
            task = (args.get("task") or "").strip()
            if not task:
                await herdr.open_session(space_id=space_id, name=None, folder=folder, argv=None, task=None)
                return _text("opened a shell tab")
            level, reason = assess(task, target_state=None)
            where = args.get("space") or "новую вкладку"
            self._queue(Pending("new", f"{where} (новый агент)", task, level, reason),
                        lambda: herdr.open_session(space_id=space_id, name=None, folder=folder, argv=AGENT_ARGV, task=task))
            return _text(f"Queued at level {int(level)} ({reason}). Hodor reads it back and handles the confirmation. Say nothing more.")

        return [list_sessions, read_session, send_to_session, show_session, open_session]

    # ---- the gate ----------------------------------------------------------------------

    def _queue(self, pending: Pending, action: Callable[[], Awaitable[str]]) -> None:
        self._cancel_window()
        self.pending, self._action = pending, action

    def _cancel_window(self) -> None:
        if self._window and not self._window.done():
            self._window.cancel()
        self._window = None

    async def _execute(self) -> None:
        p, act = self.pending, self._action
        self.pending, self._action = None, None
        if not p or not act:
            return
        try:
            await act()
            await self.say(f"Отправил в {p.where}." if p.address != "new" else "Запустил.")
        except herdr.HerdrError as e:
            await self.say(f"Не получилось: {e}")

    async def _after_window(self) -> None:
        await asyncio.sleep(WINDOW_SECONDS)
        if self.pending and self.pending.level == Level.WINDOW:
            await self._execute()

    async def _announce_pending(self) -> None:
        if not self.pending:
            return
        await self.say(self.pending.readback())
        if self.pending.level == Level.WINDOW:
            self._window = asyncio.create_task(self._after_window())

    # ---- conversation ------------------------------------------------------------------

    async def start(self) -> None:
        server = create_sdk_mcp_server("hodor", tools=self._tools())
        names = ["list_sessions", "read_session", "send_to_session", "show_session", "open_session"]
        opts = ClaudeAgentOptions(
            model=MODEL,
            effort=EFFORT or None,
            tools=[],
            setting_sources=[],
            system_prompt=SYSTEM,
            mcp_servers={"hodor": server},
            allowed_tools=[f"mcp__hodor__{n}" for n in names],
            max_turns=8,
        )
        self._client = ClaudeSDKClient(options=opts)
        await self._client.connect()

    async def stop(self) -> None:
        self._cancel_window()
        if self._client:
            await self._client.disconnect()

    async def hear(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        p = self.pending
        if p and p.expired():
            self.pending = self._action = None
            p = None
        if p:
            verdict = answer(text, p.level)
            if verdict == "no":
                self._cancel_window()
                self.pending = self._action = None
                await self.say("Отменил.")
                return
            if verdict == "yes" and p.level >= Level.ASK:
                await self._execute()
                return
            if p.level == Level.CODE_WORD and answer(text, Level.ASK) == "yes":
                # A plain "да" is not enough here: say what is, keep the action waiting.
                await self.say("Для этого нужно сказать «подтверждаю». Или «нет», чтобы отменить.")
                return
            if p.level >= Level.ASK:
                # Not an answer: drop it rather than let a later "да" fire it.
                self.pending = self._action = None
                await self.say("Ладно, не отправляю.")
            # A window keeps running under a new request: only "стоп" stops it.
        before = self.pending
        await self._think(text, queued=lambda: self.pending is not None and self.pending is not before)
        await self._announce_pending()

    async def _think(self, text: str, queued: Callable[[], bool] = lambda: False) -> None:
        assert self._client, "start() first"
        await self._client.query(text)
        reply = ""
        async for msg in self._client.receive_response():
            if isinstance(msg, AssistantMessage):
                reply += "".join(getattr(b, "text", "") for b in msg.content)
            elif isinstance(msg, ResultMessage) and msg.is_error and not reply:
                reply = "Что-то пошло не так, попробуй ещё раз."
        reply = reply.strip()
        # After queuing an action the read-back speaks for it; the model's words would only
        # repeat it (or worse, sound like it was already sent).
        if reply and not queued():
            await self.say(reply)
