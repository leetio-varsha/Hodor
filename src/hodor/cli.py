"""`hodor` command: the core in a text console, before voice.

  hodor chat       talk to Hodor by typing; announcements show up as they happen
  hodor sessions   print what every session is doing
  hodor watch      only the announcements
  hodor voice      talk by voice: sleeps until "Эй, Ходор", answers only your voice
  hodor voice --open   no wake word, no voiceprint (a quiet room only)
  hodor enroll     record your voiceprint for `hodor voice`
  hodor credits    how much of the month's ElevenLabs allowance is spent
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from . import herdr
from .announcer import Announcer


def _say(prefix: str = "Ходор"):
    async def say(text: str, _session=None) -> None:
        print(f"\r{prefix}: {text}\n> ", end="", flush=True)
    return say


async def _lines():
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    while True:
        raw = await reader.readline()
        if not raw:
            return
        yield raw.decode().strip()


async def chat() -> None:
    from .core import Hodor  # the Agent SDK loads only for chat

    say = _say()
    hodor = Hodor(say)
    await hodor.start()
    watcher = asyncio.create_task(Announcer(say).run())
    print("Ходор слушает (текстом). Пустая строка или Ctrl+D — выход.\n> ", end="", flush=True)
    try:
        async for line in _lines():
            if not line:
                break
            await hodor.hear(line)
            print("> ", end="", flush=True)
    finally:
        watcher.cancel()
        await hodor.stop()


async def sessions() -> None:
    for s in sorted(await herdr.sessions(), key=lambda s: (not s.is_agent, s.where)):
        print(s.line())


async def voice(open_mic: bool = False) -> None:
    from .voice import run  # Pipecat loads only for voice

    await run(open_mic=open_mic)


async def record(names: list[str]) -> None:
    from .rehearsal import record as rec

    await asyncio.to_thread(rec, names or None)


async def replay(files: list[str], gap: float, tail: float, sound: bool, open_mic: bool,
                 live: bool = False, only: str = "") -> None:
    from .rehearsal import script
    from .voice import run

    if not files:
        raise SystemExit("replay: назови записи, например: hodor replay wake status over@4")
    from . import herdr

    if live:
        # Really sends and hears the answers, but only inside the sandbox named here.
        herdr.ONLY = set(filter(None, only.split(",")))
        if not herdr.ONLY:
            raise SystemExit("replay --live: назови тестовые сессии, например: --only t6d,t6e")
    else:
        os.environ["HODOR_DRY_RUN"] = "1"  # a rehearsal never types into a session
        herdr.SELF = None  # and sees every session, the one it was started from included
    await run(open_mic=open_mic, script=script(files, gap), sound=sound, tail=tail, live=live)


async def voices(everyone: bool = False, names: list[str] | None = None, native: bool = False) -> None:
    from .voices import audition

    await audition(everyone=everyone, names=names, native=native)


async def enroll() -> None:
    from .listen import enroll as record

    await asyncio.to_thread(record)


async def credits() -> None:
    from . import credits as c, secrets

    now = await asyncio.to_thread(c.fetch, secrets.get("ELEVENLABS_API_KEY"))
    print(f"ElevenLabs: {now.used} из {now.limit} ({now.percent}%), обновится через {c.days(now.days_left)}.")


async def watch() -> None:
    print("Слежу за сессиями. Ctrl+C — выход.")
    await Announcer(_say()).run()


def main() -> None:
    if os.environ.pop("ANTHROPIC_API_KEY", None):
        # Claude Code would bill the API with it; without it, the Claude subscription is used.
        print("ANTHROPIC_API_KEY ignored: Hodor runs on the Claude subscription.", file=sys.stderr)
    p = argparse.ArgumentParser(prog="hodor")
    p.add_argument("command", choices=["chat", "sessions", "watch", "voice", "enroll", "voices", "record", "replay", "credits"], nargs="?", default="chat")
    p.add_argument("--open", action="store_true", help="voice: no wake word, no voiceprint")
    p.add_argument("--all", action="store_true", help="voices: every voice, not only the male ones")
    p.add_argument("--ru", action="store_true", help="voices: native Russian voices from the library")
    p.add_argument("files", nargs="*", help="replay: sample names or WAV paths, played in order; name@4 = 4 s after the previous one")
    p.add_argument("--gap", type=float, default=3.0, help="replay: seconds of silence before each file")
    p.add_argument("--tail", type=float, default=25.0, help="replay: seconds to keep running after the last file")
    p.add_argument("--sound", action="store_true", help="replay: play Hodor's answers on the real output")
    p.add_argument("--live", action="store_true", help="replay: really send, to the sessions named by --only and no others")
    p.add_argument("--only", default="", help="replay --live: the test sessions' addresses, comma-separated")
    a = p.parse_args()
    cmd = a.command
    try:
        runs = {"chat": chat, "sessions": sessions, "watch": watch, "enroll": enroll,
                "voice": lambda: voice(open_mic=a.open), "voices": lambda: voices(everyone=a.all, names=a.files, native=a.ru),
                "record": lambda: record(a.files), "credits": credits,
                "replay": lambda: replay(a.files, a.gap, a.tail, a.sound, a.open, a.live, a.only)}
        asyncio.run(runs[cmd]())
    except KeyboardInterrupt:
        pass
