"""How much of the month's ElevenLabs allowance is spent, and a warning before it runs out.

Speech synthesis and recognition draw on one monthly allowance (Starter: 40,000). A reply
read out in full costs a few thousand of it, so a busy day can end the month early, and
then Hodor goes mute without a word. He checks the account's own counter (the API is the
truth: it also counts what other tools spent), says so once when a threshold is crossed,
and keeps the figure where the model can answer «сколько осталось озвучки».
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass

from .listen import HOME

URL = "https://api.elevenlabs.io/v1/user/subscription"
STATE = HOME / "credits.json"
CHECK_SECONDS = 600.0
# Said once each per period, in this order; a later one makes the earlier ones moot.
THRESHOLDS = (75, 90, 97)


@dataclass
class Credits:
    used: int
    limit: int
    reset: float  # unix time the counter starts over

    @property
    def percent(self) -> int:
        return round(100 * self.used / self.limit) if self.limit else 0

    @property
    def days_left(self) -> int:
        return max(0, round((self.reset - time.time()) / 86400))

    def line(self) -> str:
        return f"израсходовано {self.percent}% месячного лимита, обновится через {days(self.days_left)}"


def days(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} день"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} дня"
    return f"{n} дней"


def fetch(key: str) -> Credits:
    """The account's counter. Blocking: call it in a thread."""
    req = urllib.request.Request(URL, headers={"xi-api-key": key})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.load(r)
    return Credits(int(d["character_count"]), int(d["character_limit"]), float(d.get("next_character_count_reset_unix") or 0))


def warning(c: Credits, warned: list[int]) -> tuple[int, str] | None:
    """The threshold just crossed and what to say about it, or None. `warned` holds the
    thresholds already spoken in this period."""
    crossed = [t for t in THRESHOLDS if c.percent >= t]
    if not crossed or max(crossed) in warned or any(w > max(crossed) for w in warned):
        return None
    top = max(crossed)
    when = f"Лимит обновится через {days(c.days_left)}."
    if top >= 97:
        return top, f"Озвучка на этот месяц почти закончилась: осталось {100 - c.percent} процента. {when}"
    if top >= 90:
        return top, f"Осталось меньше десятой части озвучки на этот месяц. {when}"
    return top, f"Израсходовано три четверти озвучки на этот месяц. {when}"


def load_warned(c: Credits) -> list[int]:
    """Thresholds already spoken in the period `c` belongs to (a new period starts clean)."""
    try:
        d = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return []
    return list(d.get("warned") or []) if d.get("reset") == c.reset else []


def save_warned(c: Credits, warned: list[int]) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"reset": c.reset, "warned": sorted(warned)}))
