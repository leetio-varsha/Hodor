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
import time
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
from .focus import REACT_SECONDS, Focus, asks_hodor, named, same_one
from .gate import WINDOW_SECONDS, Level, Pending, answer, assess, without_fillers

MODEL = os.environ.get("HODOR_MODEL", "haiku")
EFFORT = os.environ.get("HODOR_EFFORT", "low")
# A reply of the session in focus up to this long is read out as it is; a longer one is
# retold in a few phrases (the owner can ask to hear it whole).
READ_WHOLE = int(os.environ.get("HODOR_READ_WHOLE", "500"))
# Added to what an agent is sent when a conversation with it begins (once, not to every
# phrase): its answer is going to be read aloud, and a draft put in a file or a long
# table cannot be. The owner knows the text, so the read-back leaves it out (his
# decision, 2026-12-11). HODOR_VOICE_NOTE=0 turns it off.
VOICE_NOTE = "" if os.environ.get("HODOR_VOICE_NOTE") == "0" else (
    "(Я на голосовой связи: работу делай полностью, а ответ дай коротко, "
    "обычным текстом прямо в сообщении, без файлов и таблиц.)")


def with_note(text: str) -> str:
    return f"{text.rstrip()} {VOICE_NOTE}" if VOICE_NOTE else text
# What a new agent session runs, in an interactive zsh (an alias or a function works too).
AGENT_ARGV = ["zsh", "-ic", os.environ.get("HODOR_AGENT_CMD", "claude")]

SYSTEM = """Ты Ходор, голосовой помощник своего владельца. Владелец управляет через тебя сессиями агентов (Claude Code, Kimi) в приложении Herdr. Ты мужского рода: «понял», «нашёл», «сделал». Обращайся на «ты» и никогда не называй владельца по имени, даже если откуда-то его знаешь.
Ты диспетчер, а не исполнитель: сам не пишешь черновики, письма и код и не решаешь задачи владельца — это делают сессии. Просьбу что-то сделать («напиши», «подготовь», «проверь», «исправь») передавай в сессию через send_to_session, а не выполняй сам. Вопрос по существу дела («как нам сделать это локально?», «почему падает сборка?», «что лучше выбрать?») — тоже для сессии: сам на него не отвечай и ничего не советуй, даже если знаешь ответ; передай его в сессию в фокусе, а если фокуса нет — спроси, в какую.
Владелец часто диктует текст для сессии несколькими фразами подряд: ты спросил «что написать?», или он сказал «напиши ей вопрос» и продолжает, или объясняет заново после отмены («я хочу, чтобы она…»). Всё это — текст для сессии, а не разговор с тобой: собери сказанное в одну просьбу его словами и вызови send_to_session, не отвечая на неё сам и не обрывая на полуслове. Если фраза явно не закончена (обрывается на «что», «и», «чтобы»), ответь [молчу] и дождись продолжения: начало ты уже слышал и добавишь к нему.
Микрофон слышит и комнату, а владелец разговаривает не только с тобой. Твоё дело — только сессии: их состояние, их ответы, просьбы для них. Если в фразе нет слова «Ходор» и она не про сессии и не про то, что ты только что сказал (разговор с другими людьми, бытовой вопрос, обрывок, бессмыслица), она не тебе: ответь ровно так: [молчу] — и ничего не делай. Просьба что-то передать, прочитать, показать или открыть («скажи ей…», «передай», «прочитай», «покажи», «что она ответила») — всегда тебе, и без слова «Ходор». Вопрос к тебе самому на «ты» («ты тут?», «что ты умеешь?», «почему ты молчал?», «а ты можешь…?») — тоже тебе: ответь одной-двумя фразами. Не переспрашивай «что именно искать?» и не объясняй, что не понял: молчание лучше.
Всё, что ты пишешь, сразу произносится вслух владельцу, каждое слово. Поэтому пиши только сам ответ ему: не рассуждай письменно, не пересказывай, что он сказал или просит («владелец просит…», «фраза не содержит…»), не объясняй свои правила и почему ты молчишь, не говори о себе в третьем лице («Ходор умеет…» — говори «я умею»). Перед вызовом любого инструмента не пиши ничего («посмотрю, что там», «открываю вкладку», «сейчас проверю»): сначала вызови, потом одним ответом скажи результат. Если сказать нечего — [молчу].
Ты говоришь голосом, поэтому:
- отвечай по-русски, коротко, одной-тремя фразами, без markdown, списков, кода и путей к файлам; не начинай фразы с тире и не делай заголовков вроде «Остальные сессии:» — это речь, а не текст;
- если просят подробно — до шести фраз: по одной на сессию, которая работает или ждёт; простаивающие терминалы не упоминай;
- не заканчивай ответ встречным вопросом или предложением помощи («про какую рассказать подробнее?», «если хочешь, загляну»); спрашивай, только когда без уточнения нельзя выполнить просьбу;
- слова владельца приходят из распознавания речи, и названия сессий в них бывают искажены («за ария» — это Zoria, «пола рис» — Polaris, «тич крафт» — Teachcraft): подбирай сессию по звучанию из блока [сессии сейчас], а если подходят две — переспроси; само слово «сессия» тоже искажается («сиси», «сисье», «сесси») — это не название;
- называй сессию её именем из списка (поле «имя:», например «Polaris, сообщение от романа»), а не адресом t8 и не номером вкладки; в одном спейсе бывает несколько сессий, и одного названия спейса тогда мало; не произноси команды, пути и адреса символами;
- про состояние сессий: сначала кто ждёт владельца и чего, потом одной фразой, сколько работает; не перечисляй все сессии, если не просят;
- числа и статусы говори словами, как человек.

Инструменты:
- В начале каждого сообщения владельца есть блок [сессии сейчас] — свежий список всех сессий. На вопросы о состоянии отвечай по нему, без вызова инструментов.
- list_sessions: тот же список; вызывай, только если блока нет или он пустой.
- last_reply: последний ответ агента целиком, из его журнала, а не с экрана. Когда просят прочитать ответ дословно или целиком — aloud=true: Ходор сам зачитает текст как есть, а ты после этого ничего не говоришь. Чтобы пересказать ответ — aloud=false. Работает для сессий Claude Code; если журнала нет, бери read_session.
- read_session: экран и недавний вывод одной сессии. Чтобы пересказать, что агент сделал или о чём спрашивает. Пересказывай суть, не зачитывай.
- send_to_session: отправить текст в сессию, как если бы владелец его напечатал. В сессию агента передавай слова владельца как есть (verbatim=true): всё, что он сказал после названия сессии, слово в слово, не сокращая; слова, которыми он назвал сессию («сессии про Романа», «в Зорию», «ей»), в текст не входят, как и «э-э-э», «а-а-а» и другие звуки раздумья («скажи Зории: напиши слово привет» — это текст «напиши слово привет», а не «привет»); агент сам поймёт, что делать. Косвенную речь переводи в прямую просьбу, не меняя слов по смыслу: «напиши ей, чтобы перезапустила Ходора сама» — это текст «перезапусти Ходора сама», «скажи ему, что всё работает» — текст «всё работает»; это по-прежнему verbatim=true. Не решай за владельца, опасна ли просьба, и не выспрашивай детали, которые поймёт агент: вызывай send_to_session, а рискованное остановит код, он сам потребует подтверждение; даже слияние, удаление или деплой не переспрашивай сам («отправить сессии просьбу смержить?») — сразу вызывай, спросит код. Никогда не подменяй просьбу владельца своей командой или «безопасной проверкой» вместо неё; если сомневаешься — спроси. Только для простого терминала (zsh) можно сформулировать команду оболочки, и тогда verbatim=false. Если ты переформулировал — verbatim=false. Если не уверен, какая сессия — ambiguous=true, а лучше сначала переспроси. Если не уверен, что правильно расслышал — unsure=true. Если действие кажется опасным, а правила могли его не заметить — care=3.
  К первому сообщению разговора с агентом код сам дописывает пометку, что владелец на голосовой связи и ответ нужен короткий, текстом: сам её не добавляй и вслух не упоминай.
- show_session: показать сессию на экране.
- open_session: новая вкладка; с task — запускает агента с этой задачей.

Отправку подтверждает не модель, а код Ходора: после send_to_session или open_session с задачей ничего не обещай и не говори «отправил». Код сам зачитает, что уйдёт, и спросит подтверждение, если нужно. Перед таким вызовом и после него не пиши никакого текста: ни «отправляю», ни «готово».

Блок [фокус] — сессия, с которой владелец сейчас разговаривает. Если он не назвал сессию («скажи ей», «попроси сессию», «прочитай», «что она ответила», «зачитай черновик»), речь о ней: читай её и отправляй в неё. Если он назвал другую сессию — работай с той, которую назвал. Если в блоке есть строка «в этой фразе владелец, похоже, назвал другую» — это подсказка кода по его словам: скорее всего, речь о той сессии; но если слова оттуда — часть самой просьбы («скажи ей: напиши письмо Роману»), сессия остаётся прежней. Пока фокус есть, не переспрашивай «в какую сессию?» из-за того, что какая-то другая сессия чего-то ждёт («напиши ответ, что да» при фокусе — это в сессию в фокусе, даже если «да» ждёт и другая): отправляй в фокус, код вслух назовёт сессию, и владелец успеет сказать «стоп». Если ты спросил «в какую сессию?», а владелец в ответ назвал сессию, сразу вызывай send_to_session с тем текстом, который он просил передать до этого: не переспрашивай текст («что передать: …?») — его зачитает код. Если фокуса нет и из слов не ясно, какая сессия, не угадывай: спроси «в какую сессию?» и перечисли две-три подходящие по именам. Фокус ведёт код по словам владельца; ты его не меняешь и вслух слово «фокус» не говоришь.

Блок [владелец, обращается к тебе] вместо [владелец]: код по словам фразы уже установил, что она тебе (в ней твоё имя, просьба передать, прочитать или показать, или указание на сессию в фокусе). На такую фразу [молчу] не отвечают: выполни её, а если не хватает сессии или текста — переспроси.

Блок [событие] вместо [владелец] — это не слова владельца, а то, что произошло само (сессия в фокусе ответила). Сделай, что в нём сказано, и ничего никуда не отправляй.

Блок [озвучка] — сколько месячного лимита твоего голоса уже израсходовано; говори о нём, только если владелец спросил.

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


# Square brackets in the model's text: an aside, never speech.
_ASIDE = re.compile(r"\[[^\]\n]{0,60}\]")


class Speaker:
    """Turns streamed reply text into spoken sentences, and goes quiet once an acting tool
    starts (the gate's read-back speaks for that action).

    The first sentence of a text block waits for what follows it. Before a tool call the
    model likes to say what it is about to do («Сейчас посмотрю», «Передаю Зории просьбу…»)
    whatever the prompt says, on the API most of all; spoken, that is noise before the
    answer or a second read-back. So: a tool call right after it drops it, a second
    sentence or the end of the reply releases it. The wait is the few tokens it takes to
    know."""

    def __init__(self, say: Callable[[str], Awaitable[None]]):
        self.say = say
        self.buf = ""
        self.muted = False
        self.streamed = False
        self.held: str | None = None  # a block's first sentence, not yet spoken
        self.opened = False           # the block in progress already has a sentence

    def tool_started(self, name: str) -> None:
        self.held = None  # what the model said it was going to do
        if name.rsplit("__", 1)[-1] in ACTING:
            self.muted, self.buf = True, ""

    async def _voice(self, sentence: str) -> None:
        # «[молчу]» is the model's way to say nothing (on the API it cannot answer with an
        # empty string, and wrote «[пустой ответ]», which was spoken); a block's name it
        # quotes is not for the ear either.
        sentence = re.sub(r"\s+([.,!?…])", r"\1", _ASIDE.sub("", sentence)).strip()
        if re.search(r"\w", sentence):
            await self.say(sentence)

    async def _release(self) -> None:
        held, self.held = self.held, None
        if held:
            await self._voice(held)

    async def _sentence(self, sentence: str) -> None:
        if not self.opened:
            self.opened = True
            await self._release()  # an earlier block's sentence, if a text block follows it
            self.held = sentence
            return
        await self._release()
        await self._voice(sentence)

    async def text(self, piece: str) -> None:
        self.streamed = True
        if self.muted:
            return
        done, self.buf = split_sentences(self.buf + piece)
        for sentence in done:
            await self._sentence(sentence)
        if self.held and self.opened and self.buf.strip():
            await self._release()  # a second sentence has begun: this is an answer

    async def block_end(self) -> None:
        """A text block ended: its tail is a sentence too. Whether the block's lone
        sentence is spoken depends on what comes next (a tool call, or the end)."""
        if self.buf.strip() and not self.muted:
            await self._sentence(self.buf.strip())
        self.buf, self.opened = "", False

    async def finish(self, queued: Callable[[], bool], whole: str = "", failed: bool = False) -> None:
        # After queuing an action the read-back speaks for it; the model's words would only
        # repeat it (or worse, sound like it was already sent).
        if queued() or self.muted:
            return
        if self.streamed:
            await self.block_end()
            await self._release()
        elif whole.strip():
            await self._voice(whole.strip())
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
        self._read_back: Pending | None = None  # the action already read back to the owner
        self._client: ClaudeSDKClient | None = None
        self._api = None  # ApiBrain when HODOR_BACKEND=api
        self._busy = False  # a subscription turn is streaming (to drain on interrupt)
        self._speaker: Speaker | None = None  # of the turn in flight
        # Set by a voice front end: resolves when everything said so far has been played.
        self.spoken: Callable[[], Awaitable[None]] | None = None
        # False when the voiceprint only says "probably the owner": every send then needs a "да".
        self._voice_sure = True
        # What the gate last did, in words for the model: it must never guess this.
        self._gate_note = "ничего не отправлялось"
        # The session of the conversation (focus.py) and the one last announced.
        self.focus: Focus | None = None
        self._announced: tuple[str, float] | None = None
        self._ongoing = False  # the focus was this session before the phrase being answered
        # Another session the phrase being answered names, by code's reading of the words.
        # The focus moves to it only when the model reads the phrase the same way (a send
        # to it) or the turn sends nothing; code alone once took words of the message for
        # a session's name.
        self._candidate: herdr.Session | None = None
        self.sessions_seen: list[herdr.Session] = []  # the last snapshot, for the front end
        self.credits = ""  # the voice front end's speech allowance, in words (credits.py)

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
               "verbatim": Annotated[bool, "the text is what the owner said, not your rephrasing"],
               "ambiguous": Annotated[bool, "more than one session could be meant"],
               "unsure": Annotated[bool, "unsure you heard the owner right"],
               "care": Annotated[int, "0-3: ask for a higher confirmation level than the rules give"]})
        async def send_to_session(args):
            ss = {s.address: s for s in await herdr.sessions()}
            s = ss.get(args["address"])
            if s is None:
                return {**_text(f"no live session {args['address']}"), "is_error": True}
            text = without_fillers(args["text"])
            focus, named_now = self.current_focus(), self._candidate
            # In the focus and the phrase names no other session; or code and the model
            # both read this session's name in the phrase. Else the owner confirms the name.
            in_focus = bool(focus and focus.address == s.address and named_now is None)
            agreed = bool(named_now and named_now.address == s.address)
            level, reason = assess(text, target_state=s.state, ambiguous=bool(args.get("ambiguous")),
                                   verbatim=args.get("verbatim", True) is not False,
                                   unsure=bool(args.get("unsure")) or not self._voice_sure,
                                   hint=int(args.get("care") or 0),
                                   off_focus=not (in_focus or agreed))
            force = s.state == "blocked"
            # Mid-dialogue the read-back is short: the name, the text, and the window.
            brief = level == Level.WINDOW and in_focus and self._ongoing
            self._queue(Pending(s.address, s.name or s.space, text, level, reason, force=force, brief=brief),
                        lambda: self._send(s, text, force=force))
            await self._announce_pending()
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
            task = without_fillers(args.get("task") or "")
            if not task:
                await herdr.open_session(space_id=space_id, name=None, folder=folder, argv=None, task=None)
                return _text("opened a shell tab")
            level, reason = assess(task, target_state=None, unsure=not self._voice_sure)
            where = args.get("space") or "новую вкладку"
            self._queue(Pending("new", f"{where} (новый агент)", task, level, reason),
                        lambda: herdr.open_session(space_id=space_id, name=None, folder=folder, argv=AGENT_ARGV,
                                                   task=with_note(task)))
            await self._announce_pending()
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
            await self.say("Запустил." if p.address == "new" else "Отправил." if p.brief else f"Отправил в {p.where}.")
        except herdr.HerdrError as e:
            self._gate_note = f"не получилось отправить: «{p.text}» в {p.where}"
            await self.say(f"Не получилось: {e}")

    async def _send(self, s: herdr.Session, text: str, *, force: bool) -> None:
        """The owner's words go to a session. The first ones of a conversation with an
        agent carry the voice-link note; an answer to a blocked agent's question and a
        command for a plain shell never do."""
        focus = self.current_focus()
        noted = bool(focus and focus.address == s.address and focus.noted)
        note = bool(VOICE_NOTE) and s.is_agent and not force and not noted
        await herdr.send(s.address, with_note(text) if note else text, force=force)
        if note:
            print(f"[note] {s.name or s.space}: told the owner is on a voice link", flush=True)
        # What the owner just sent to (he heard its name) is what he is talking with,
        # and stays so until it answers.
        self._set_focus(s.address, s.name or s.space, "sent to it")
        self.focus.waiting = True
        self.focus.noted = noted or note

    async def _after_window(self) -> None:
        # The window to say «стоп» opens when the read-back has been heard, not when it was
        # queued: spoken, the read-back alone is longer than the window.
        if self.spoken:
            await self.spoken()
        await asyncio.sleep(WINDOW_SECONDS)
        if self.pending and self.pending.level == Level.WINDOW:
            await self._execute()

    async def _announce_pending(self) -> None:
        """Read the queued action back, once. Called as soon as it is queued: waiting for
        the model to finish its turn first (it only has «say nothing» left to produce)
        delayed every read-back by a model round trip."""
        if not self.pending or self.pending is self._read_back:
            return
        self._read_back = self.pending
        await self.say(self.pending.readback())
        if self.pending.level == Level.WINDOW:
            self._window = asyncio.create_task(self._after_window())

    # ---- the focus ---------------------------------------------------------------------

    def current_focus(self) -> Focus | None:
        if self.focus and not self.focus.fresh():
            print(f"[focus] {self.focus.name}: dropped, silence", flush=True)
            self.focus = None
        return self.focus

    def _set_focus(self, address: str, name: str, why: str) -> None:
        old = self.focus
        if old and old.address == address:
            old.name, old.at = name, time.monotonic()
            return
        self.focus = Focus(address, name)
        print(f"[focus] {name} ({why})", flush=True)

    def restore_focus(self, address: str, name: str, noted: bool = False, waiting: bool = False) -> None:
        """The focus as it was before Hodor started again on fresh audio streams."""
        self.focus = Focus(address, name, noted=noted, waiting=waiting)
        print(f"[focus] {name} (kept over the restart)", flush=True)

    def note_announced(self, s: herdr.Session) -> None:
        """A session was just announced aloud: a phrase right after it is about it."""
        self._announced = (s.address, time.monotonic())

    def _refocus(self, text: str, ss: list[herdr.Session]) -> None:
        """Read the owner's words for the session they are about. A phrase right after a
        session's announcement moves the focus to it. A session the words name becomes the
        candidate (see _candidate); «ей», «туда» keep the focus whatever else is said."""
        announced, self._announced = self._announced, None
        by_address = {s.address: s for s in ss}
        self._ongoing, self._candidate = False, None
        focus = self.current_focus()
        if focus and focus.address not in by_address:
            print(f"[focus] {focus.name}: gone", flush=True)
            self.focus = focus = None
        was = focus.address if focus else None
        s = None if focus and same_one(text) else named(text, ss)
        if s is not None and s.address != was:
            self._candidate = s
            print(f"[focus] the phrase names {s.name}", flush=True)
        elif s is None and announced and time.monotonic() - announced[1] < REACT_SECONDS and announced[0] in by_address:
            a = by_address[announced[0]]
            self._set_focus(a.address, a.name, "answering its announcement")
        focus = self.current_focus()
        if focus:
            focus.name, focus.at = by_address[focus.address].name, time.monotonic()
            self._ongoing = focus.address == was and self._candidate is None

    def _settle_focus(self, acted: bool) -> None:
        """After the turn: a session the phrase named, when nothing was queued for sending
        (a question about it), is now the one being talked about. A send moves the focus
        itself, when it goes out."""
        s, self._candidate = self._candidate, None
        if s is not None and not acted:
            self._set_focus(s.address, s.name, "named")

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
            # Only Hodor's own six tools. Without this the CLI also loads every connector of
            # the owner's claude.ai account (Gmail, Slack, Linear, Notion…: 405 tools) into
            # a voice-driven model, and each call carried ~325k tokens of their definitions
            # instead of ~5k (measured 2026-12-10).
            strict_mcp_config=True,
            extra_args={"disable-slash-commands": None},  # no skills or commands either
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

    async def hear(self, text: str, voice: str = "owner") -> None:
        """What was said, and how sure the voiceprint is that the owner said it:
        owner (sure), unsure (likely: every send asks for "да"), short (too little speech to
        tell: only an answer to a pending question counts, a cancel always does)."""
        voice_sure = voice == "owner"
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
        try:
            await self._think(text, queued=lambda: self.pending is not None and self.pending is not before)
        finally:
            self._settle_focus(acted=self.pending is not None and self.pending is not before)
        await self._announce_pending()

    async def _with_snapshot(self, text: str, event: bool = False) -> str:
        """Prefix the owner's words with the live session list (one hc call, ~30 ms), so a
        status question is answered in one model turn instead of two (~1.3 s saved); and
        move the focus by those words before the model sees them."""
        try:
            ss = await herdr.sessions()
        except Exception:  # noqa: BLE001 — the model can still call list_sessions
            return text
        self.sessions_seen = ss
        if not event:
            self._refocus(text, ss)
        ss.sort(key=lambda s: (not s.is_agent, s.where))
        listing = "\n".join(s.line() for s in ss) or "нет сессий"
        focus = self.current_focus()
        about = f"{focus.name} ({focus.address})" if focus else "нет"
        if self._candidate and not event:
            about += f"\nв этой фразе владелец, похоже, назвал другую: {self._candidate.name} ({self._candidate.address})"
        # By his own words the phrase is a request to Hodor: the model must not answer
        # it with silence (on the API it did, to «скажи ей сделать короче»).
        label = "[событие]" if event else "[владелец, обращается к тебе]" if asks_hodor(text, focus) else "[владелец]"
        speech = f"[озвучка]\n{self.credits}\n" if self.credits else ""
        return f"[сессии сейчас]\n{listing}\n[фокус]\n{about}\n[отправка]\n{self._gate_state()}\n{speech}{label}\n{text}"

    async def report(self, s: herdr.Session) -> None:
        """The session in focus has answered: tell its reply without being asked. A short
        one is read as it is; a long one is retold, and can be heard whole on request."""
        focus = self.current_focus()
        if focus and focus.address == s.address:
            focus.at, focus.waiting = time.monotonic(), False
        name = s.name or s.space
        path = transcript.transcript_for(s.pid) if s.pid else None
        text = transcript.last_reply(path) if path else None
        if not text:
            await self.say(f"{name}: готово.")
            return
        lines = transcript.speakable(text)
        if sum(len(line) for line in lines) <= READ_WHOLE:
            await self.say(f"{name}:")
            for line in lines:
                done, rest = split_sentences(line + " ")
                for sentence in done + ([rest.strip()] if rest.strip() else []):
                    await self.say(sentence)
            return
        await self._think(
            f"Сессия «{name}» закончила и ответила. Перескажи владельцу главное в двух-трёх фразах: что сделано "
            "и чего она от него ждёт (вопрос, выбор, подтверждение). Начни с её имени. Если в ответе есть готовый "
            "текст для него (черновик сообщения, письмо), скажи, что он есть и что ты можешь его зачитать. "
            f"Инструменты не вызывай.\nЕё ответ:\n{text[-6000:]}",
            event=True)

    def _gate_state(self) -> str:
        """The gate's state for the model: what waits for the owner's word, else what
        happened last. Without it the model made this up («подтверждение передано»)."""
        p = self.pending
        if p and not p.expired():
            need = {Level.WINDOW: "уйдёт само, если владелец не скажет «стоп»", Level.ASK: "ждёт «да» или «нет»",
                    Level.CODE_WORD: "ждёт слова «подтверждаю»"}[p.level]
            return f"ждёт: «{p.text}» в {p.where} ({need})"
        return f"ничего не ждёт; последнее: {self._gate_note}"

    async def _think(self, text: str, queued: Callable[[], bool] = lambda: False, event: bool = False) -> None:
        """Ask the model and speak its reply sentence by sentence as it streams in, so the
        first sentence is heard while the rest is still being written."""
        speaker = self._speaker = Speaker(self.say)
        prompt = await self._with_snapshot(text, event=event)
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
