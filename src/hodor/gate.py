"""The confirmation gate. Sessions run with --dangerously-skip-permissions, so this is the
only thing between a misheard sentence and an action.

Levels (docs/DESIGN.md):
  0 RUN          read-only: status, summaries, showing a session, opening a session
  1 WINDOW       an ordinary instruction to a session: read back, sent after a short window
                 unless the user says stop
  2 ASK          answering an agent that waits for a person, or anything unclear: read back,
                 sent only after "да"
  3 CODE_WORD    merge, push, deploy, prod, delete, messages to people, money: read back,
                 sent only after "подтверждаю"

Rules here set the floor. The model may ask for a higher level, never a lower one. Whether
the user confirmed is decided here, from the user's own words, never by the model.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import IntEnum


class Level(IntEnum):
    RUN = 0
    WINDOW = 1
    ASK = 2
    CODE_WORD = 3


WINDOW_SECONDS = 3.0
# A confirmation is only good for a while: an old "да" must not fire a forgotten action.
PENDING_TTL = 45.0
CODE_WORD = "подтверждаю"

# Stems, matched at word starts, case-insensitive; Russian and English, spoken and typed.
_RISKY = [
    # git and releases
    r"merge", r"мерж", r"мердж", r"смерж", r"смердж", r"вмерж",
    r"push", r"пуш", r"запуш", r"force", r"форс",
    r"rebase", r"ребейз", r"reset", r"ресет",
    r"deploy", r"деплой", r"задеплой", r"выкат", r"release", r"релиз", r"зарелиз",
    r"rollback", r"откат",
    r"prod", r"прод",  # prod, production, прод, продакшн (not продолжай: see _SAFE)
    r"tag", r"тег",
    # destruction
    r"delete", r"удал", r"снес", r"сотр", r"drop", r"дроп", r"truncate",
    r"rm\s+-", r"wipe", r"очист", r"purge",
    r"migrat", r"миграц", r"накат",
    # secrets
    r"secret", r"секрет", r"token", r"токен", r"парол", r"password", r"ключ",
    # people and the outside world
    r"slack", r"слак", r"jira", r"джир", r"telegram", r"телеграм", r"тг\b",
    r"отправь (ему|ей|им|в канал|клиент)",
    r"напиши (ему|ей|им|в канал|клиент)", r"опубликуй", r"publish", r"запость", r"post\b",
    r"\bmr\b", r"\bpr\b", r"пулл?-?реквест", r"pull request", r"merge request",
    # money
    r"оплат", r"заплат", r"перевед", r"refund", r"возврат",
]
# Words that start like a risky stem but are not risky.
_SAFE = [r"продолж", r"продум", r"продукт", r"проду", r"тегир", r"почти"]
# A letter is risky when it is being sent, not when it is drafted or read: «напиши
# черновик письма» asked for the code word, and the owner drafts letters all day (his
# decision, 2026-12-11). Without a sending verb these words leave the level alone; the
# read-back and the window still stand between a misheard phrase and the session.
_LETTER = [r"email", r"e-mail", r"письм", r"почт"]
_SENDING = [r"отправ", r"отошл", r"вышл", r"разошл", r"перешл", r"пошл(?:и|ите|ю|[её]м|[её]шь)\b", r"шл(?:и|ите)\b",
            r"ответь", r"отвеча", r"скинь", r"сбрось", r"send", r"forward", r"reply to", r"mail to"]

# Money is risky when it is being moved, not when it is mentioned: «как сделать это локально,
# чтобы не платить деньги» asked for the code word (the owner's run and decision,
# 2026-12-11). The acts themselves (оплати, заплати, переведи, возврат) are risky above;
# these words raise the level only next to a verb of paying.
_MONEY = [r"деньг", r"money", r"плат[её]ж", r"invoice", r"счёт", r"счет(?!чик)", r"billing", r"биллинг",
          r"budget", r"бюджет"]
_PAYING = [r"оплат", r"заплат", r"перевед", r"перевод", r"верн(?:и|ите|уть|[её]м)\b", r"refund", r"возврат",
           r"спиш", r"куп(?:и|ите|ить|им)\b", r"выстав",
           r"pay\b", r"charge", r"transfer", r"buy\b", r"spend"]

_RISKY_RE = re.compile(r"(?<![\w-])(" + "|".join(_RISKY) + r")", re.IGNORECASE)
_SAFE_RE = re.compile(r"(?<![\w-])(" + "|".join(_SAFE) + r")", re.IGNORECASE)
_LETTER_RE = re.compile(r"(?<![\w-])(" + "|".join(_LETTER) + r")", re.IGNORECASE)
_SENDING_RE = re.compile(r"(?<![\w-])(" + "|".join(_SENDING) + r")", re.IGNORECASE)
_MONEY_RE = re.compile(r"(?<![\w-])(" + "|".join(_MONEY) + r")", re.IGNORECASE)
_PAYING_RE = re.compile(r"(?<![\w-])(" + "|".join(_PAYING) + r")", re.IGNORECASE)

_YES = {"да", "ага", "угу", "давай", "отправляй", "отправь", "отправить", "шли", "жми", "верно", "правильно",
        "конечно", "подтверждаю", "утверждаю", "yes", "yep", "go", "ок", "окей", "ok"}
# The code word as recognition may write it: «подтверждаю» came through as «утверждаю».
_CODE_WORDS = {CODE_WORD, "утверждаю"}
_NO = {"нет", "стоп", "стой", "отмена", "отмени", "не", "не надо", "погоди", "подожди",
       "no", "stop", "cancel", "wait"}


# The sounds of thinking aloud, as recognition writes them: «э-э-э», «а-а», «м-м-м», «эм».
_FILLER = re.compile(r"\s*,?\s*(?<![\w-])(?:[эа]+(?:-[эа]+)+|м+(?:-м+)+|э+м+|э{2,}|м{3,})(?![\w-])\s*,?\s*", re.IGNORECASE)


def without_fillers(text: str) -> str:
    """What the owner said, without the «э-э-э» between the words: a session gets the
    request, not the hesitation («подготовить, э-э-э, черновик» -> «подготовить черновик»)."""
    if not _FILLER.search(text):
        return text.strip()
    out = re.sub(r"\s+([.!?,…:;])", r"\1", _FILLER.sub(" ", text))
    return re.sub(r"\s{2,}", " ", out).strip().lstrip(",.;: ")


def risky_words(text: str) -> list[str]:
    """The risky stems found in `text`, ignoring the known safe look-alikes."""
    found = []
    for m in _RISKY_RE.finditer(text):
        tail = text[m.start():]
        if _SAFE_RE.match(tail):
            continue
        found.append(m.group(0).lower())
    if _SENDING_RE.search(text):
        found += [m.group(0).lower() for m in _LETTER_RE.finditer(text) if not _SAFE_RE.match(text[m.start():])]
    if _PAYING_RE.search(text):
        found += [m.group(0).lower() for m in _MONEY_RE.finditer(text)]
    return found


def assess(text: str, *, target_state: str | None, ambiguous: bool = False,
           verbatim: bool = True, unsure: bool = False, hint: int = 0,
           off_focus: bool = False) -> tuple[Level, str]:
    """The level for sending `text` to a session, and why."""
    reasons = []
    level = Level.WINDOW
    words = risky_words(text)
    if words:
        level = Level.CODE_WORD
        reasons.append("опасные слова: " + ", ".join(sorted(set(words))))
    if target_state == "blocked":
        level = max(level, Level.ASK)
        reasons.append("агент ждёт ответа человека")
    if ambiguous:
        level = max(level, Level.ASK)
        reasons.append("подходит больше одной сессии")
    if off_focus:
        # Not the session of the conversation: the owner confirms the name he hears.
        level = max(level, Level.ASK)
        reasons.append("это не та сессия, с которой мы сейчас говорим")
    if not verbatim:
        level = max(level, Level.ASK)
        reasons.append("это не дословно твои слова")
    if unsure:
        level = max(level, Level.ASK)
        reasons.append("не уверен, что расслышал")
    if hint > level:
        level = Level(min(hint, Level.CODE_WORD))
        reasons.append("модель просит осторожности")
    return level, "; ".join(reasons) or "обычная просьба"


def _norm(text: str) -> str:
    return re.sub(r"[^\w\s-]", " ", text.lower()).strip()


def answer(text: str, level: Level) -> str:
    """How the user's utterance answers a pending action: 'yes', 'no' or 'other'.

    'yes' needs the code word at level 3, a short yes at level 2. A 'no' word anywhere
    cancels. Anything longer than a short reply is 'other': a new request, not an answer.
    """
    t = _norm(text)
    words = t.split()
    if not words:
        return "other"
    if any(w in _NO for w in words) or t in _NO:
        return "no"
    if level >= Level.CODE_WORD:
        return "yes" if _CODE_WORDS & set(words) and len(words) <= 4 else "other"
    if len(words) <= 3 and any(w in _YES for w in words):
        return "yes"
    return "other"


@dataclass
class Pending:
    address: str
    where: str
    text: str
    level: Level
    reason: str
    force: bool = False      # the agent is blocked: hc send needs --force
    brief: bool = False      # the dialogue with this session is under way: fewer words
    since: float = field(default_factory=time.monotonic)

    def expired(self) -> bool:
        return time.monotonic() - self.since > PENDING_TTL

    def readback(self) -> str:
        if self.level == Level.WINDOW and self.brief:
            return f"В {self.where}: «{self.text.rstrip('. ')}»."
        if self.level == Level.WINDOW:
            return f"Отправляю в {self.where}: «{self.text}». Скажи «стоп», чтобы отменить."
        if self.level == Level.ASK:
            return f"Отправить в {self.where}: «{self.text}»? Скажи «да» или «нет»."
        return (f"Это рискованно ({self.reason}). Отправить в {self.where}: «{self.text}»? "
                f"Скажи «{CODE_WORD}», чтобы отправить.")
