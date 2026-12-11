"""Herdr and hc: what the sessions are doing, and the few ways Hodor acts on them.

Everything goes through Herdr's own CLIs (`hc`, `herdr-app`); nothing here types into a
terminal except `send`, and only the gate (gate.py) decides when `send` runs.
"""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass

# Hodor's own terminal, if it runs inside Herdr: never listed, announced or written to.
SELF = os.environ.get("HC_TERMINAL_ID")
# A sandbox for rehearsals that really send: when set, these are the only sessions Hodor
# sees or can touch (`hodor replay --live --only t6d,t6e`).
ONLY: set[str] = set(filter(None, os.environ.get("HODOR_ONLY", "").split(",")))
# Sessions the live Hodor leaves alone: not listed, not announced, not written to (the
# rehearsal sandbox, while a rehearsal uses it).
IGNORE: set[str] = set(filter(None, os.environ.get("HODOR_IGNORE", "").split(",")))


@dataclass
class Session:
    address: str        # hc terminal id, e.g. "t8"
    where: str          # "Space / Tab"
    app: str            # claude-code, kimi-code, zsh, ...
    state: str | None   # idle | working | done | blocked | error | None (plain programs)
    msg: str | None     # the agent's own one-line status
    title: str | None
    cwd: str | None
    space_id: str | None
    tab_id: str | None
    pid: int | None = None  # the foreground process (the agent), when hc reports it
    name: str = ""          # what it is called aloud; set by sessions() (focus.name_sessions)

    @property
    def space(self) -> str:
        return self.where.split(" / ")[0]

    @property
    def is_agent(self) -> bool:
        return self.state is not None or self.app not in ("zsh", "bash", "fish", "sh")

    def line(self) -> str:
        bits = [f"{self.address}", f"имя: {self.name or self.space}", self.where, self.app, self.state or "-"]
        if self.title:
            bits.append(f"«{self.title}»")
        if self.msg:
            bits.append(f"says: {self.msg}")
        return " | ".join(bits)


class HerdrError(RuntimeError):
    pass


async def _run(*argv: str, timeout: float = 15, env: dict[str, str] | None = None) -> str:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise HerdrError(f"{argv[0]} {argv[1]}: timed out")
    if proc.returncode != 0:
        raise HerdrError(f"{' '.join(argv[:2])}: {err.decode().strip()[:300] or 'failed'}")
    return out.decode()


def _session(d: dict) -> Session:
    status = d.get("status") or {}
    if isinstance(status, str):  # `hc ls` gives the bare state
        status = {"state": status}
    labels = d.get("labels") or {}
    fg = d.get("foreground") or {}
    app = status.get("app") or d.get("agent") or (fg.get("argv") or ["?"])[0].rsplit("/", 1)[-1]
    return Session(
        address=d["address"],
        where=labels.get("where") or d.get("where") or d["address"],
        app=app,
        state=status.get("state"),
        msg=status.get("msg"),
        title=d.get("title"),
        cwd=d.get("cwd"),
        space_id=labels.get("herdr.space"),
        tab_id=labels.get("herdr.tab"),
        pid=fg.get("pid"),
    )


async def sessions() -> list[Session]:
    """Every live terminal but Hodor's own, with each agent's status line."""
    listed = json.loads(await _run("hc", "ls", "--json"))["terminals"]
    addrs = [t["address"] for t in listed if t.get("state") == "live" and t["address"] != SELF and _allowed(t["address"])]
    details = await asyncio.gather(*(_run("hc", "get", a, "--json") for a in addrs), return_exceptions=True)
    out = []
    for a, d in zip(addrs, details):
        if isinstance(d, Exception):
            continue
        out.append(_session(json.loads(d)))
    from .focus import name_sessions

    name_sessions(out)
    return out


def _allowed(address: str) -> bool:
    return address not in IGNORE and (not ONLY or address in ONLY)


def _check(address: str) -> None:
    if address == SELF:
        raise HerdrError("that is Hodor's own terminal")
    if not _allowed(address):
        raise HerdrError(f"{address} is outside the rehearsal sandbox")


async def get(address: str) -> Session:
    """One terminal, freshly read (its spoken name needs its neighbours: see sessions())."""
    if not _allowed(address):
        raise HerdrError(f"{address} is outside the rehearsal sandbox")
    return _session(json.loads(await _run("hc", "get", address, "--json")))


async def read(address: str, lines: int = 60) -> str:
    """The terminal's screen plus recent history, as text."""
    _check(address)
    return await _run("hc", "read", address, "--lines", str(max(5, min(lines, 400))))


def _as_owner() -> dict[str, str]:
    """The environment without the terminal id hc signs a message with."""
    return {k: v for k, v in os.environ.items() if k != "HC_TERMINAL_ID"}


def _dry(what: str) -> bool:
    """In a rehearsal (HODOR_DRY_RUN) nothing reaches a session or the Herdr window: the
    recordings talk to the real model about the real sessions, and it may decide to act."""
    if not os.environ.get("HODOR_DRY_RUN"):
        return False
    print(f"[dry run] {what}", flush=True)
    return True


async def send(address: str, text: str, *, force: bool = False) -> str:
    """Paste `text` into the terminal and press Enter. Only the gate calls this."""
    _check(address)
    if _dry(f"would send to {address}: {text!r}"):
        return "{}"
    argv = ["hc", "send", "--json"] + (["--force"] if force else []) + [address, text]
    # Sent from a Herdr terminal, hc wraps the text as <hc from="t67">…</hc> and the agent
    # takes it for another session's message, not its user's: a test session answered that
    # it would not act on such a request. These are the owner's own words, passed by his
    # gate, so they arrive as typed (his decision, 2026-12-10). Hodor is then the only
    # guard against a misheard phrase.
    return await _run(*argv, env=_as_owner())


async def mark(state: str) -> None:
    """Label Hodor's own terminal with his state (`hodor=<state>`; empty removes it), for
    whoever shows it: the switch in the Herdr status bar reads it. Never an error."""
    if not SELF or os.environ.get("HODOR_DRY_RUN"):
        return
    try:
        await _run("hc", "label", SELF, f"hodor={state}")
    except Exception:  # noqa: BLE001 — a label is not worth a failure
        pass


async def show(address: str) -> None:
    """Bring the terminal's space, tab and pane to the front in Herdr."""
    _check(address)
    if _dry(f"would show {address}"):
        return
    await _run("herdr-app", "do", "pane.focus", "--terminal", address)


async def open_session(*, space_id: str | None, name: str | None, folder: str | None,
                       argv: list[str] | None, task: str | None) -> str:
    """A new tab, optionally running an agent with a first message."""
    if _dry(f"would open a tab (space {space_id}, task {task!r})"):
        return "{}"
    cmd = ["herdr-app", "do", "tab.new", "--focus", "false"]
    if space_id:
        cmd += ["--space", space_id]
    if name:
        cmd += ["--name", name]
    if folder:
        cmd += ["--folder", folder]
    if argv:
        cmd += ["--argv", json.dumps(argv)]
    if task:
        cmd += ["--task", task]
    return await _run(*cmd)


async def events():
    """Live terminal snapshots from `hc events --json`, one dict per change."""
    proc = await asyncio.create_subprocess_exec(
        "hc", "events", "--json", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    try:
        assert proc.stdout
        async for raw in proc.stdout:
            try:
                yield json.loads(raw)
            except json.JSONDecodeError:
                continue
    finally:
        if proc.returncode is None:
            proc.kill()
