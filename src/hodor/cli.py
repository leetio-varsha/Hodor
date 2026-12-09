"""`hodor` command: the core in a text console, before voice.

  hodor chat       talk to Hodor by typing; announcements show up as they happen
  hodor sessions   print what every session is doing
  hodor watch      only the announcements
  hodor voice      talk by voice (microphone + headphones)
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from . import herdr
from .announcer import Announcer


def _say(prefix: str = "Ходор"):
    async def say(text: str) -> None:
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


async def voice() -> None:
    from .voice import run  # Pipecat loads only for voice

    await run()


async def watch() -> None:
    print("Слежу за сессиями. Ctrl+C — выход.")
    await Announcer(_say()).run()


def main() -> None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is set: Hodor would bill the API instead of the Claude subscription. Unset it.")
    p = argparse.ArgumentParser(prog="hodor")
    p.add_argument("command", choices=["chat", "sessions", "watch", "voice"], nargs="?", default="chat")
    cmd = p.parse_args().command
    try:
        asyncio.run({"chat": chat, "sessions": sessions, "watch": watch, "voice": voice}[cmd]())
    except KeyboardInterrupt:
        pass
