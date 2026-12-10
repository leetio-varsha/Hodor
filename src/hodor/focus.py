"""Which session the owner is talking with, and what each session is called aloud.

A space may hold several sessions («Polaris» held five): each gets a spoken name of its
own, used in announcements, read-backs and by the model. The focus is the one session of
the conversation right now. It is set here, from the owner's own words or his «да», never
by the model: a send goes out after the short window only when the model's target is the
session in focus; anything else waits for a «да» to a read-back that names the session.
"""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field

# The focus is dropped after this long without a word about it.
FOCUS_SECONDS = float(os.environ.get("HODOR_FOCUS", "180"))
# A session that was sent something stays in focus until it answers, at most this long.
WAITING_SECONDS = 1800.0
# A phrase this soon after a session was announced, naming no session, is about that one.
REACT_SECONDS = 20.0

_WORD = re.compile(r"[^\W\d_]+")
# Words a spoken name does not end on.
_LINKS = {"в", "во", "на", "от", "для", "по", "из", "к", "с", "со", "у", "о", "об", "и", "за", "до", "при", "про", "без", "над", "под", "или", "не",
          "the", "a", "of", "for", "to", "and", "in", "on", "with"}
_TRANSLIT = [
    ("sch", "ш"), ("sh", "ш"), ("ch", "ч"), ("zh", "ж"), ("kh", "х"), ("ph", "ф"), ("th", "т"), ("ck", "к"),
    ("ee", "и"), ("ea", "и"), ("oo", "у"), ("ia", "ия"), ("ya", "я"), ("yu", "ю"), ("qu", "кв"),
    ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"), ("f", "ф"), ("g", "г"), ("h", "х"), ("i", "и"),
    ("j", "дж"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"),
    ("s", "с"), ("t", "т"), ("u", "у"), ("v", "в"), ("w", "в"), ("x", "кс"), ("y", "и"), ("z", "з"),
]


def russian(word: str) -> str:
    """A Latin word in a rough Russian spelling («Zoria» -> «зория»)."""
    rest, ru = word.lower(), ""
    while rest:
        for src, dst in _TRANSLIT:
            if rest.startswith(src):
                ru, rest = ru + dst, rest[len(src):]
                break
        else:
            ru, rest = ru + rest[0], rest[1:]
    return ru


def spoken_names(names: list[str], limit: int = 40) -> list[str]:
    """Session names as recognition should expect to hear them: each Latin word as it is and
    in a rough Russian spelling («Zoria» -> «Зория»). The owner says them in Russian, and
    recognition wrote «в Зории» as «за ария»."""
    out: list[str] = []
    for name in names:
        for word in re.findall(r"[A-Za-zА-Яа-яЁё]{3,}", name):
            forms = [word]
            if word.isascii():
                forms.append(russian(word).capitalize())
            out += [f for f in forms if f not in out]
    return out[:limit]


def short_title(title: str, words: int = 3) -> str:
    """A session title cut down to something sayable: no brackets, numbers or marks, the
    first few words, no dangling «в» or «для» at the end."""
    plain = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", title)
    toks = [t for t in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", plain)][:words]
    while len(toks) > 1 and toks[-1].lower() in _LINKS:
        toks.pop()
    return " ".join(toks)


def _tab(s) -> str:
    return s.where.split(" / ", 1)[1] if " / " in s.where else ""


def name_sessions(ss: list) -> None:
    """Sets `name` on each session: the space alone when it holds one agent, else the
    space and what tells this session from its neighbours — the tab when it is a word of
    its own («Home, test»), otherwise the start of the title («Polaris, сообщение от
    романа»)."""
    agents = Counter(s.space for s in ss if s.state is not None)
    tabs = Counter((s.space, _tab(s)) for s in ss)
    for s in ss:
        tab = _tab(s)
        if s.state is not None and agents[s.space] <= 1 or not tab:
            s.name = s.space
            continue
        own_tab = tabs[(s.space, tab)] == 1 and len(_WORD.findall(tab)) > 0 and not tab.isdigit()
        tail = tab if own_tab or not s.title else short_title(s.title) or tab
        s.name = f"{s.space}, {tail}"
    twice = Counter(s.name for s in ss)
    for s in ss:
        tab = _tab(s)
        if twice[s.name] > 1 and tab and not s.name.endswith(f", {tab}"):
            s.name = f"{s.name}, {tab}"


# Words of talking to Hodor about any session: in a title they single nothing out
# («скажи тестовой сессии» must not pick «Мастер-сессия»).
_COMMON = ("сесс", "вклад", "терминал", "агент", "скаж", "сказ", "напи", "проч", "прочт", "ответ", "попрос",
           "спрос", "отправ", "слов", "сдела", "посмотр", "провер", "session", "agent")


def _stem(word: str) -> str | None:
    """A word with its ending cut, to meet its other cases («Зории» ~ «Зория»)."""
    w = word.lower()
    return w[:max(4, len(w) - 2)] if len(w) >= 4 else None


def _stems(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text or ""):
        forms = [w, russian(w)] if w.isascii() else [w]
        out |= {st for f in forms if (st := _stem(f))}
    return out


def named(text: str, ss: list):
    """The one agent session the owner's words name, or None when they name none or could
    mean several. A space's name picks the space; words of the tab and the title, when no
    neighbour shares them, pick the session inside it."""
    heard = [w.lower() for w in _WORD.findall(text)]

    def hits(stems: set[str]) -> int:
        return sum(1 for st in stems if any(w.startswith(st) for w in heard))

    agents = [s for s in ss if s.state is not None]
    spaces: dict[str, list] = {}
    for s in agents:
        spaces.setdefault(s.space, []).append(s)
    said = [sp for sp in spaces if hits(_stems(sp))]
    if len(said) > 1:
        return None
    pool = spaces[said[0]] if said else agents
    if said and len(pool) == 1:
        return pool[0]
    own = {s.address: {st for st in _stems(_tab(s)) | _stems(s.title or "") if not st.startswith(_COMMON)}
           for s in pool}
    shared = Counter(st for stems in own.values() for st in stems)
    score = {s.address: hits({st for st in own[s.address] if shared[st] == 1}) for s in pool}
    best = max(score.values(), default=0)
    winners = [s for s in pool if score[s.address] == best]
    return winners[0] if best and len(winners) == 1 else None


@dataclass
class Focus:
    address: str
    name: str
    at: float = field(default_factory=time.monotonic)  # the last word about it
    waiting: bool = False                              # it was sent something and has not answered

    def fresh(self) -> bool:
        return time.monotonic() - self.at < (WAITING_SECONDS if self.waiting else FOCUS_SECONDS)
