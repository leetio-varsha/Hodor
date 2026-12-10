"""Hodor's conversation loop, independent of voice: text in, text out.

`Hodor.hear(text)` takes what the user said. A pending action is answered by the gate from
the user's own words first; anything else goes to Claude (Agent SDK, Claude subscription)
with the Herdr tools. Whatever Hodor says goes through `say`, so the same core serves a
text console now and a voice pipeline later.
"""
from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    StreamEvent,
    create_sdk_mcp_server,
    tool,
)

from . import herdr, transcript
from .gate import WINDOW_SECONDS, Level, Pending, answer, assess

MODEL = os.environ.get("HODOR_MODEL", "haiku")
EFFORT = os.environ.get("HODOR_EFFORT", "low")
# What a new agent session runs (the personal account's Claude Code, as Yuri starts it).
AGENT_ARGV = ["zsh", "-ic", os.environ.get("HODOR_AGENT_CMD", "minion")]

SYSTEM = """Ты Ходор, голосовой помощник своего владельца. Владелец управляет через тебя сессиями агентов (Claude Code, Kimi) в приложении Herdr. Ты мужского рода: «понял», «нашёл», «сделал». Обращайся на «ты» и никогда не называй владельца по имени, даже если откуда-то его знаешь.
Микрофон слышит и комнату: если фраза явно обращена не к тебе (разговор с другими людьми, обрывок, бессмыслица), ответь пустой строкой и ничего не делай.
Ты говоришь голосом, поэтому:
- отвечай по-русски, коротко, одной-тремя фразами, без markdown, списков, кода и путей к файлам; не начинай фразы с тире и не делай заголовков вроде «Остальные сессии:» — это речь, а не текст;
- если просят подробно — до шести фраз: по одной на сессию, которая работает или ждёт; простаивающие терминалы не упоминай;
- не заканчивай ответ встречным вопросом или предложением помощи («про какую рассказать подробнее?», «если хочешь, загляну»); спрашивай, только когда без уточнения нельзя выполнить просьбу;
- слова владельца приходят из распознавания речи, и названия сессий в них бывают искажены («за ария» — это Zoria, «пола рис» — Polaris, «тич крафт» — Teachcraft): подбирай сессию по звучанию из блока [сессии сейчас], а если подходят две — переспроси;
- называй сессии по спейсу и задаче («Зория, монетизация»), а не по адресу t8; не произноси команды, пути и адреса символами;
- про состояние сессий: сначала кто ждёт владельца и чего, потом одной фразой, сколько работает; не перечисляй все сессии, если не просят;
- числа и статусы говори словами, как человек.

Инструменты:
- В начале каждого сообщения владельца есть блок [сессии сейчас] — свежий список всех сессий. На вопросы о состоянии отвечай по нему, без вызова инструментов.
- list_sessions: тот же список; вызывай, только если блока нет или он пустой.
- last_reply: последний ответ агента целиком, из его журнала, а не с экрана. Когда просят прочитать ответ дословно или целиком — aloud=true: Ходор сам зачитает текст как есть, а ты после этого ничего не говоришь. Чтобы пересказать ответ — aloud=false. Работает для сессий Claude Code; если журнала нет, бери read_session.
- read_session: экран и недавний вывод одной сессии. Чтобы пересказать, что агент сделал или о чём спрашивает. Пересказывай суть, не зачитывай.
- send_to_session: отправить текст в сессию, как если бы владелец его напечатал. В сессию агента передавай слова владельца как есть (verbatim=true): всё, что он сказал после названия сессии, слово в слово, не сокращая («скажи Зории: напиши слово привет» — это текст «напиши слово привет», а не «привет»); агент сам поймёт, что делать. Не решай за владельца, опасна ли просьба, и не выспрашивай детали, которые поймёт агент: вызывай send_to_session, а рискованное остановит код, он сам потребует подтверждение. Никогда не подменяй просьбу владельца своей командой или «безопасной проверкой» вместо неё; если сомневаешься — спроси. Только для простого терминала (zsh) можно сформулировать команду оболочки, и тогда verbatim=false. Если ты переформулировал — verbatim=false. Если не уверен, какая сессия — ambiguous=true, а лучше сначала переспроси. Если не уверен, что правильно расслышал — unsure=true. Если действие кажется опасным, а правила могли его не заметить — care=3.
- show_session: показать сессию на экране.
- open_session: новая вкладка; с task — запускает агента с этой задачей.

Отправку подтверждает не модель, а код Ходора: после send_to_session или open_session с задачей ничего не обещай и не говори «отправил». Код сам зачитает, что уйдёт, и спросит подтверждение, если нужно. Перед таким вызовом и после него не пиши никакого текста: ни «отправляю», ни «готово».

Блок [отправка] в каждом сообщении — единственная правда о том, что отправлено, отменено или ждёт подтверждения. Подтверждения («да», «подтверждаю») принимает код, а не ты. Если владелец подтверждает или спрашивает про отправку, отвечай строго по этому блоку; если там ничего не ждёт — скажи, что подтверждать нечего, и что команду надо повторить. Никогда не говори «подтверждение передано», «стоит в очереди» или «отправил», если этого нет в блоке. Сами блоки вслух не называй («блок отправки», «список сессий»): говори просто, что произошло.

Никогда не выдумывай статус сессии: только из блока [сессии сейчас] или из инструментов."""


# Tools whose call hands the turn to the gate: from their start on, the read-back speaks.
ACTING = {"send_to_session", "open_session"}
# subscription (Agent SDK, Claude plan) or api (Claude API, billed per token; see api_brain).
BACKEND = os.environ.get("HODOR_BACKEND", "subscription")
# A sentence is done when its end mark is followed by a space (the next delta started).
_SENTENCE = re.compile(r"(?<=[.!?…])\s+")


def split_sentences(buf: str) -> tuple[list[str], str]:
    """Finished sentences in `buf`, and the unfinished rest."""
    parts = _SENTENCE.split(buf)
    return [p.strip() for p in parts[:-1] if p.strip()], parts[-1]


class Speaker:
    """Turns streamed reply text into spoken sentences, and goes quiet once an acting tool
    starts (the gate's read-back speaks for that action)."""

    def __init__(self, say: Callable[[str], Awaitable[None]]):
        self.say = say
        self.buf = ""
        self.muted = False
        self.streamed = False

    def tool_started(self, name: str) -> None:
        if name.rsplit("__", 1)[-1] in ACTING:
            self.muted, self.buf = True, ""

    async def text(self, piece: str) -> None:
        self.streamed = True
        if self.muted:
            return
        done, self.buf = split_sentences(self.buf + piece)
        for sentence in done:
            await self.say(sentence)

    async def block_end(self) -> None:
        """A text block ended: say its tail before any tool runs."""
        if self.buf.strip() and not self.muted:
            await self.say(self.buf.strip())
        self.buf = ""

    async def finish(self, queued: Callable[[], bool], whole: str = "", failed: bool = False) -> None:
        # After queuing an action the read-back speaks for it; the model's words would only
        # repeat it (or worse, sound like it was already sent).
        if queued() or self.muted:
            return
        if self.streamed:
            await self.block_end()
        elif whole.strip():
            await self.say(whole.strip())
        elif failed:
            await self.say("Что-то пошло не так, попробуй ещё раз.")


def _text(s: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": s}]}


class Hodor:
    def __init__(self, say: Callable[[str], Awaitable[None]]):
        self.say = say
        self.pending: Pending | None = None
        self._action: Callable[[], Awaitable[str]] | None = None
        self._window: asyncio.Task | None = None
        self._client: ClaudeSDKClient | None = None
        self._api = None  # ApiBrain when HODOR_BACKEND=api
        self._busy = False  # a subscription turn is streaming (to drain on interrupt)
        self._speaker: Speaker | None = None  # of the turn in flight
        # Set by a voice front end: resolves when everything said so far has been played.
        self.spoken: Callable[[], Awaitable[None]] | None = None
        # False when the voiceprint only says "probably Yuri": every send then needs a "да".
        self._voice_sure = True
        # What the gate last did, in words for the model: it must never guess this.
        self._gate_note = "ничего не отправлялось"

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

        @tool("last_reply", "The agent's last finished reply, full text, from its Claude Code transcript (not the screen). aloud=true: Hodor reads it out verbatim himself and you add nothing.",
              {"address": Annotated[str, "hc address, e.g. t8"], "aloud": Annotated[bool, "read it out verbatim instead of returning it"]})
        async def last_reply(args):
            try:
                s = await herdr.get(args["address"])
            except herdr.HerdrError as e:
                return {**_text(str(e)), "is_error": True}
            path = transcript.transcript_for(s.pid) if s.pid else None
            text = transcript.last_reply(path) if path else None
            if not text:
                return {**_text("no transcript for this session (not Claude Code?): use read_session"), "is_error": True}
            if args.get("aloud"):
                for line in transcript.speakable(text):
                    done, rest = split_sentences(line + " ")
                    for sentence in done + ([rest.strip()] if rest.strip() else []):
                        await self.say(sentence)
                if self._speaker:
                    self._speaker.muted = True  # the reading is the answer; nothing after it
                # The model sees what was read: asked to read "the draft" again, it can tell
                # whether the reply held one or only pointed at a file.
                return _text(f"Read aloud in full ({len(text)} chars); say nothing more now. What was read:\n{text[-6000:]}")
            return _text(text[-12000:])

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
                                   unsure=bool(args.get("unsure")) or not self._voice_sure,
                                   hint=int(args.get("care") or 0))
            force = s.state == "blocked"
            # Named by its space; with its tab too when the space holds several sessions.
            crowded = sum(1 for o in ss.values() if o.space == s.space) > 1
            where = s.where.replace(" / ", ", ") if crowded else s.space
            self._queue(Pending(s.address, where, text, level, reason, force=force),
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
            level, reason = assess(task, target_state=None, unsure=not self._voice_sure)
            where = args.get("space") or "новую вкладку"
            self._queue(Pending("new", f"{where} (новый агент)", task, level, reason),
                        lambda: herdr.open_session(space_id=space_id, name=None, folder=folder, argv=AGENT_ARGV, task=task))
            return _text(f"Queued at level {int(level)} ({reason}). Hodor reads it back and handles the confirmation. Say nothing more.")

        return [list_sessions, last_reply, read_session, send_to_session, show_session, open_session]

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
            # A barge-in cancels the turn, never a send half-way through.
            await asyncio.shield(act())
            self._gate_note = f"отправлено: «{p.text}» в {p.where}"
            await self.say(f"Отправил в {p.where}." if p.address != "new" else "Запустил.")
        except herdr.HerdrError as e:
            self._gate_note = f"не получилось отправить: «{p.text}» в {p.where}"
            await self.say(f"Не получилось: {e}")

    async def _after_window(self) -> None:
        # The window to say «стоп» opens when the read-back has been heard, not when it was
        # queued: spoken, the read-back alone is longer than the window.
        if self.spoken:
            await self.spoken()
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
        if BACKEND == "api":
            from .api_brain import ApiBrain

            self._api = ApiBrain(SYSTEM, self._tools())
            return
        server = create_sdk_mcp_server("hodor", tools=self._tools())
        names = ["list_sessions", "last_reply", "read_session", "send_to_session", "show_session", "open_session"]
        opts = ClaudeAgentOptions(
            model=MODEL,
            effort=EFFORT or None,
            tools=[],
            setting_sources=[],
            system_prompt=SYSTEM,
            mcp_servers={"hodor": server},
            allowed_tools=[f"mcp__hodor__{n}" for n in names],
            max_turns=8,
            include_partial_messages=True,
        )
        self._client = ClaudeSDKClient(options=opts)
        await self._client.connect()

    async def stop(self) -> None:
        self._cancel_window()
        if self._client:
            await self._client.disconnect()

    async def hear(self, text: str, voice: str = "yuri") -> None:
        """What was said, and how sure the voiceprint is that Yuri said it:
        yuri (sure), unsure (likely: every send asks for "да"), short (too little speech to
        tell: only an answer to a pending question counts, a cancel always does)."""
        voice_sure = voice == "yuri"
        self._voice_sure = voice_sure
        text = text.strip()
        if not text:
            return
        p = self.pending
        if p and p.expired():
            self._gate_note = f"не отправлено, ответа не дождался: «{p.text}» в {p.where}"
            self.pending = self._action = None
            p = None
        if voice == "short":
            if not p:
                return  # a short phrase with no question pending: cannot tell who; ignore
            verdict = answer(text, p.level)
            if verdict == "no":
                self._cancel_window()
                self._gate_note = f"отменено владельцем: «{p.text}» в {p.where}"
                self.pending = self._action = None
                await self.say("Отменил.")
            elif verdict == "yes" and p.level <= Level.ASK:
                # (at the window level it is on its way anyway: «да» only skips the wait)
                self._cancel_window()
                await self._execute()
            elif verdict == "yes" or answer(text, Level.ASK) == "yes":
                await self.say("Не узнаю голос по одному слову. Скажи целиком: «подтверждаю, отправляй».")
            return
        if p:
            verdict = answer(text, p.level)
            if verdict == "no":
                self._cancel_window()
                self._gate_note = f"отменено владельцем: «{p.text}» в {p.where}"
                self.pending = self._action = None
                await self.say("Отменил.")
                return
            if verdict == "yes" and p.level == Level.CODE_WORD and not voice_sure:
                await self.say("Не уверен, что это твой голос. Скажи «подтверждаю» ещё раз, чётко.")
                return
            if verdict == "yes" and p.level >= Level.ASK:
                await self._execute()
                return
            if verdict == "yes":  # «да» during the window: send now, do not ask the model
                self._cancel_window()
                await self._execute()
                return
            if p.level == Level.CODE_WORD and answer(text, Level.ASK) == "yes":
                # A plain "да" is not enough here: say what is, keep the action waiting.
                await self.say("Для этого нужно сказать «подтверждаю». Или «нет», чтобы отменить.")
                return
            if p.level >= Level.ASK:
                # Not an answer: drop it rather than let a later "да" fire it.
                self._gate_note = f"не отправлено, владелец заговорил о другом: «{p.text}» в {p.where}"
                self.pending = self._action = None
                await self.say("Ладно, не отправляю.")
            # A window keeps running under a new request: only "стоп" stops it.
        before = self.pending
        await self._think(text, queued=lambda: self.pending is not None and self.pending is not before)
        await self._announce_pending()

    async def _with_snapshot(self, text: str) -> str:
        """Prefix the owner's words with the live session list (one hc call, ~30 ms), so a
        status question is answered in one model turn instead of two (~1.3 s saved)."""
        try:
            ss = await herdr.sessions()
        except Exception:  # noqa: BLE001 — the model can still call list_sessions
            return text
        ss.sort(key=lambda s: (not s.is_agent, s.where))
        listing = "\n".join(s.line() for s in ss) or "нет сессий"
        return f"[сессии сейчас]\n{listing}\n[отправка]\n{self._gate_state()}\n[владелец]\n{text}"

    def _gate_state(self) -> str:
        """The gate's state for the model: what waits for the owner's word, else what
        happened last. Without it the model made this up («подтверждение передано»)."""
        p = self.pending
        if p and not p.expired():
            need = {Level.WINDOW: "уйдёт само, если владелец не скажет «стоп»", Level.ASK: "ждёт «да» или «нет»",
                    Level.CODE_WORD: "ждёт слова «подтверждаю»"}[p.level]
            return f"ждёт: «{p.text}» в {p.where} ({need})"
        return f"ничего не ждёт; последнее: {self._gate_note}"

    async def _think(self, text: str, queued: Callable[[], bool] = lambda: False) -> None:
        """Ask the model and speak its reply sentence by sentence as it streams in, so the
        first sentence is heard while the rest is still being written."""
        speaker = self._speaker = Speaker(self.say)
        prompt = await self._with_snapshot(text)
        if self._api is not None:
            ok = await self._api.think(prompt, speaker)
            await speaker.finish(queued, failed=not ok)
            return
        assert self._client, "start() first"
        self._busy = True
        await self._client.query(prompt)
        whole = ""  # the full text, for a CLI that sends no stream events
        failed = False
        async for msg in self._client.receive_response():
            if isinstance(msg, StreamEvent):
                if msg.parent_tool_use_id is not None:
                    continue
                ev = msg.event
                kind = ev.get("type")
                if kind == "content_block_start":
                    block = ev.get("content_block") or {}
                    if block.get("type") == "tool_use":
                        speaker.tool_started(block.get("name", ""))
                elif kind == "content_block_delta":
                    delta = ev.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        await speaker.text(delta.get("text", ""))
                elif kind == "content_block_stop":
                    await speaker.block_end()
            elif isinstance(msg, AssistantMessage):
                whole += "".join(getattr(b, "text", "") for b in msg.content)
            elif isinstance(msg, ResultMessage) and msg.is_error:
                failed = True
        self._busy = False
        await speaker.finish(queued, whole, failed)

    async def interrupt(self) -> None:
        """After the task running a turn was cancelled: stop the model and read the rest of
        that turn's stream, so the next query does not receive the old answer."""
        if self._api is not None or not self._client or not self._busy:
            return
        try:
            await self._client.interrupt()
            async with asyncio.timeout(5):
                async for _ in self._client.receive_response():
                    pass
        except Exception as e:  # noqa: BLE001 — a stuck client is reported, not fatal
            print(f"[interrupt] {e!r}", flush=True)
        self._busy = False
