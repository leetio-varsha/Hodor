"""Audition ElevenLabs voices: each one introduces itself in Russian through the same
model and output device Hodor uses. Pick one with HODOR_VOICE=<id>.

    hodor voices            the account's male voices (Hodor speaks as a man)
    hodor voices --all      every voice in the account
    hodor voices george will   only these, by name
    hodor voices --ru       native Russian voices from the ElevenLabs library (they work
                            by id without being added to the account)
"""
from __future__ import annotations

import json
import urllib.request

from . import secrets

API = "https://api.elevenlabs.io/v1"
RATE = 24000
LINE = "Голос номер {n}, {name}. Зория готова. Мастер-сессия ждёт твоего ответа по пяти пунктам."


def _call(path: str, key: str, body: dict | None = None) -> bytes:
    req = urllib.request.Request(
        f"{API}{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"xi-api-key": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def listing(key: str, everyone: bool) -> list[dict]:
    voices = json.loads(_call("/voices", key))["voices"]
    if not everyone:
        voices = [v for v in voices if (v.get("labels") or {}).get("gender") == "male"]
    return voices


def library(key: str, language: str = "ru", each: int = 6) -> list[dict]:
    """Trending library voices native to `language`: `each` male, then `each` female."""
    found = []
    for gender in ("male", "female"):
        page = json.loads(_call(f"/shared-voices?page_size={each}&language={language}&gender={gender}&sort=trending", key))
        found += page.get("voices", [])
    return found


async def audition(everyone: bool = False, names: list[str] | None = None, native: bool = False) -> None:
    import pyaudio

    from .voice import TTS_MODEL, VOICE, _device

    key = secrets.get("ELEVENLABS_API_KEY")
    import os

    out_idx, out_name = _device("out", os.environ.get("HODOR_OUT"))
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=RATE, output=True, output_device_index=out_idx)
    voices = library(key) if native else listing(key, everyone or bool(names))
    if names:
        wanted = [n.lower() for n in names]
        voices = [v for v in voices if v["name"].split(" - ")[0].lower() in wanted]
    print(f"Звук: {out_name}. Голосов: {len(voices)}. Модель: {TTS_MODEL}.\n")
    try:
        for n, v in enumerate(voices, 1):
            name = v["name"].split(" - ")[0]
            mark = "  <- сейчас" if v["voice_id"] == VOICE else ""
            print(f"{n:>2}. {v['name']}  [{v['voice_id']}]{mark}", flush=True)
            audio = _call(
                f"/text-to-speech/{v['voice_id']}?output_format=pcm_{RATE}", key,
                {"text": LINE.format(n=n, name=name), "model_id": TTS_MODEL, "language_code": "ru"},
            )
            stream.write(audio)
            stream.write(b"\x00" * RATE)  # half a second of silence between voices
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()
    print("\nВыбрать: скажи номер, или запусти Ходора с HODOR_VOICE=<id из скобок>.")
