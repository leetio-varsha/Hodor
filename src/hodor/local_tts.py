"""Speech made on this machine, without a paid service.

`HODOR_TTS=say` puts the macOS system voice where ElevenLabs stood. It costs nothing and
has no monthly allowance; it sounds like a system voice. Each phrase is synthesized whole
(about 0.1 s for each second of speech on an M4) and then played, so the first sound of a
phrase comes a little later than from a streaming service.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
import wave
from collections.abc import AsyncGenerator, AsyncIterator
from pathlib import Path

from pipecat.frames.frames import ErrorFrame, Frame
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService

SAY_VOICE = os.environ.get("HODOR_SAY_VOICE", "Milena")
SAY_RATE = os.environ.get("HODOR_SAY_RATE")  # words a minute; the voice's own pace when unset
SAY_SAMPLE_RATE = 22050
_CHUNK = SAY_SAMPLE_RATE * 2 // 5  # 0.2 s of 16-bit mono


# Milena reads « and » aloud, as the word "backslash" (heard in a round trip through
# recognition, 2026-12-11), and every confirmation of Hodor's quotes the text it will send.
_QUOTES = str.maketrans("", "", "«»“”„‟\"")


def for_say(text: str) -> str:
    """`text` as the system voice should get it: without the marks it would read aloud."""
    return re.sub(r"\s{2,}", " ", text.translate(_QUOTES)).strip()


def say_voices() -> dict[str, str]:
    """The voices installed on this Mac: name -> locale («Milena» -> «ru_RU»)."""
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout
    found = {}
    for line in out.splitlines():
        m = re.match(r"(.+?)\s+([a-z]{2,3}_[A-Z0-9]{2,3})\s+#", line)
        if m:
            # («Milena (Russian (Russia))» on newer systems: the name is what precedes it;
            # «Milena (Enhanced)» stays whole, the quality is part of the name)
            name = re.sub(r"\s*\((?!Enhanced|Premium).*\)\s*$", "", m.group(1).strip())
            found.setdefault(name, m.group(2))
    return found


async def say_pcm(text: str, voice: str = SAY_VOICE, rate: str | None = SAY_RATE) -> bytes:
    """`text` spoken by a macOS voice: 16-bit mono PCM at SAY_SAMPLE_RATE."""
    with tempfile.TemporaryDirectory(prefix="hodor-say-") as d:
        src, out = Path(d) / "text.txt", Path(d) / "speech.wav"
        src.write_text(for_say(text), encoding="utf-8")  # (from a file: a phrase may begin with a dash)
        cmd = ["say", "-v", voice, *(["-r", str(rate)] if rate else []),
               f"--data-format=LEI16@{SAY_SAMPLE_RATE}", "-o", str(out), "-f", str(src)]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try:
            _, err = await proc.communicate()
        except asyncio.CancelledError:
            proc.kill()  # the phrase was dropped mid-synthesis
            raise
        if proc.returncode != 0:
            raise RuntimeError(f"say: {err.decode(errors='replace').strip() or proc.returncode}")
        with wave.open(str(out), "rb") as w:
            return w.readframes(w.getnframes())


class SayTTSService(TTSService):
    """The macOS system voice as a Pipecat speech service."""

    Settings = TTSSettings

    def __init__(self, *, voice: str = SAY_VOICE, rate: str | None = SAY_RATE, **kwargs):
        super().__init__(push_start_frame=True, push_stop_frames=True,
                         settings=TTSSettings(model=None, voice=voice, language=None), **kwargs)
        # `say` falls back to the system voice without a word when the name is unknown.
        have = say_voices()
        if voice not in have:
            russian = ", ".join(n for n, loc in have.items() if loc.startswith("ru")) or "ни одного"
            raise RuntimeError(f"голоса «{voice}» на этом Mac нет; русские голоса: {russian}")
        self._voice, self._rate = voice, rate

    def can_generate_metrics(self) -> bool:
        return True

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame, None]:
        async def chunks() -> AsyncIterator[bytes]:
            pcm = await say_pcm(text, self._voice, self._rate)
            for i in range(0, len(pcm), _CHUNK):
                yield pcm[i:i + _CHUNK]

        try:
            await self.start_tts_usage_metrics(text)
            async for frame in self._stream_audio_frames_from_iterator(
                chunks(), in_sample_rate=SAY_SAMPLE_RATE, context_id=context_id):
                await self.stop_ttfb_metrics()
                yield frame
        except Exception as e:  # noqa: BLE001 — a phrase that failed is reported, the pipeline lives
            yield ErrorFrame(error=f"say: {e}")
        finally:
            await self.stop_ttfb_metrics()
