"""Hodor speaks first: when an agent finishes a turn or starts waiting for a person.

Watches `hc events` and reports a session whose status turns `done` or `blocked`: only
which session (by its spoken name: a space may hold several) and what happened, never the
agent's status line (it can hold a whole shell command). Details are for the owner to ask. Hodor's own terminal and plain shells are
ignored.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from . import herdr

# Agents flip between states quickly; a state must hold this long before it is reported.
SETTLE = 2.0
# The same session is not reported again within this window unless its message changed.
QUIET = 60.0


# Status lines of an agent stopped on a tool permission prompt.
_APPROVAL = ("approve", "permission", "allow", "разреш", "подтверд")


def phrase(s: herdr.Session) -> str | None:
    msg = (s.msg or "").strip().lower()
    who = s.name or s.space
    if s.state == "blocked":
        if msg.startswith(_APPROVAL):
            return f"{who} ждёт подтверждения."
        return f"{who} ждёт тебя."
    if s.state == "done":
        return f"{who}: готово."
    if s.state == "error":
        return f"{who}: ошибка."
    return None


class Announcer:
    def __init__(self, say: Callable[..., Awaitable[None]]):
        self.say = say  # say(text, session)
        # Sessions whose every stop is reported, however soon after the last one (the one
        # the owner is talking with: each of its replies matters).
        self.always: Callable[[herdr.Session], bool] = lambda s: False
        self.state: dict[str, str | None] = {}
        self.last: dict[str, tuple[float, str]] = {}
        self._timers: dict[str, asyncio.Task] = {}

    async def run(self) -> None:
        # `hc events`: first a snapshot {"terminals": [...]}, then JSON-RPC notifications
        # {"method": "event", "params": {"terminal", "type", "data", "seq"}} per fact change
        # (status, title, labels, ...), "heartbeat" every 15 s, "missed" + a new snapshot if
        # we fall behind. On a status change the session is re-read with `hc get`.
        async for event in herdr.events():
            if "terminals" in event:  # snapshot: remember, never announce
                for raw in event["terminals"]:
                    if raw.get("state") == "live":
                        self.state[raw["address"]] = herdr._session(raw).state
                continue
            params = event.get("params") or {}
            if event.get("method") != "event" or params.get("type") != "status":
                continue
            address = params.get("terminal")
            if not address or address == herdr.SELF:
                continue
            try:
                s = await herdr.get(address)
            except herdr.HerdrError:
                continue
            self.seen(s)

    def seen(self, s: herdr.Session) -> None:
        """A fresh look at one session: announce it if it just stopped for a reason."""
        before = self.state.get(s.address)
        self.state[s.address] = s.state
        if not s.is_agent or s.state == before:
            return
        if s.state in ("done", "blocked", "error") and before not in ("done", "blocked", "error"):
            self._later(s)
        elif s.address in self._timers:
            self._timers.pop(s.address).cancel()  # went back to work before settling

    def _later(self, s: herdr.Session) -> None:
        old = self._timers.pop(s.address, None)
        if old:
            old.cancel()

        async def fire():
            await asyncio.sleep(SETTLE)
            self._timers.pop(s.address, None)
            if self.state.get(s.address) != s.state:
                return
            try:  # its name depends on its neighbours
                s.name = next((o.name for o in await herdr.sessions() if o.address == s.address), "")
            except Exception:  # noqa: BLE001 — the space alone will do
                pass
            text = phrase(s)
            if not text:
                return
            seen = self.last.get(s.address)
            if seen and time.monotonic() - seen[0] < QUIET and seen[1] == text and not self.always(s):
                return
            self.last[s.address] = (time.monotonic(), text)
            await self.say(text, s)

        self._timers[s.address] = asyncio.create_task(fire())
