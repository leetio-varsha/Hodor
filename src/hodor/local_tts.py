"""Speech made on this machine, without a paid service and its monthly allowance.

HODOR_TTS picks who speaks instead of ElevenLabs:

- `silero`: Silero v5, made for Russian (voices eugene, aidar: male; baya, xenia,
  kseniya: female). About 0.03 s a phrase on an M4 Max. CC BY-NC-SA 4.0: not for a product.
- `piper`: Piper voices (dmitri, denis, ruslan: male; irina: female). About 0.06 s.
- `say`: the macOS system voice. About 0.7 s a phrase; the owner turned Milena down by ear.

HODOR_LOCAL_VOICE names the voice. Each phrase is synthesized whole and then played.
Silero and Piper read only Russian letters, so the text goes through `speakable` first.
The engines are an optional dependency group (`uv sync --group local-tts`); the model files
live in HODOR_TTS_DIR (default ~/.local/share/hodor/tts), fetched by scripts/fetch-models.sh.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
import threading
import wave
from collections.abc import AsyncGenerator, AsyncIterator
from pathlib import Path

from pipecat.frames.frames import ErrorFrame, Frame
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService

from .speakable import speakable

TTS_DIR = Path(os.environ.get("HODOR_TTS_DIR", Path.home() / ".local/share/hodor/tts"))
LOCAL_VOICE = os.environ.get("HODOR_LOCAL_VOICE")
SILERO_URL = "https://models.silero.ai/models/tts/ru/v5_ru.pt"
PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/tree/main/ru/ru_RU"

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


class _WholePhraseTTS(TTSService):
    """A voice that makes a phrase in one go: `_synth` (blocking, run in a thread) gives
    16-bit mono PCM and its sample rate."""

    Settings = TTSSettings

    def __init__(self, *, voice: str, **kwargs):
        super().__init__(push_start_frame=True, push_stop_frames=True,
                         settings=TTSSettings(model=None, voice=voice, language=None), **kwargs)
        self._lock = threading.Lock()  # two phrases may be in flight; the model makes one at a time

    def _synth(self, text: str) -> tuple[bytes, int]:
        raise NotImplementedError

    def can_generate_metrics(self) -> bool:
        return True

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame, None]:
        def make() -> tuple[bytes, int]:
            with self._lock:
                return self._synth(speakable(text))

        try:
            await self.start_tts_usage_metrics(text)
            pcm, rate = await asyncio.to_thread(make)

            async def chunks() -> AsyncIterator[bytes]:
                step = rate * 2 // 5
                for i in range(0, len(pcm), step):
                    yield pcm[i:i + step]

            async for frame in self._stream_audio_frames_from_iterator(chunks(), in_sample_rate=rate, context_id=context_id):
                await self.stop_ttfb_metrics()
                yield frame
        except Exception as e:  # noqa: BLE001 — a phrase that failed is reported, the pipeline lives
            yield ErrorFrame(error=f"{type(self).__name__}: {e}")
        finally:
            await self.stop_ttfb_metrics()


class SileroTTSService(_WholePhraseTTS):
    """Silero v5 Russian."""

    VOICES = ("eugene", "aidar", "baya", "xenia", "kseniya")
    RATE = 48000

    def __init__(self, *, voice: str | None = None, **kwargs):
        voice = voice or LOCAL_VOICE or "eugene"
        if voice not in self.VOICES:
            raise RuntimeError(f"у Silero нет голоса «{voice}»; есть: {', '.join(self.VOICES)}")
        path = TTS_DIR / "silero" / "v5_ru.pt"
        if not path.exists():
            raise RuntimeError(f"нет модели Silero: запусти scripts/fetch-models.sh silero (или положи {SILERO_URL} в {path})")
        super().__init__(voice=voice, **kwargs)
        import torch

        torch.set_num_threads(4)
        self._torch = torch
        self._model = torch.package.PackageImporter(str(path)).load_pickle("tts_models", "model")
        self._model.to(torch.device("cpu"))
        self._speaker = voice
        self._synth("Проверка.")  # the first phrase costs seconds; pay before the owner speaks

    def _synth(self, text: str) -> tuple[bytes, int]:
        if not re.search(r"[а-яё]", text, re.IGNORECASE):
            return b"", self.RATE  # nothing it can say (it raises on a text without Russian letters)
        audio = self._model.apply_tts(text=text, speaker=self._speaker, sample_rate=self.RATE)
        return (audio * 32767).clamp(-32768, 32767).to(self._torch.int16).numpy().tobytes(), self.RATE


class PiperLocalTTSService(_WholePhraseTTS):
    """A Piper voice, run in this process."""

    def __init__(self, *, voice: str | None = None, **kwargs):
        voice = voice or LOCAL_VOICE or "dmitri"
        path = TTS_DIR / "piper" / f"ru_RU-{voice}-medium.onnx"
        if not path.exists() or not path.with_suffix(".onnx.json").exists():
            have = ", ".join(sorted(p.name.split("-")[1] for p in (TTS_DIR / "piper").glob("ru_RU-*-medium.onnx"))) or "ни одного"
            raise RuntimeError(f"нет голоса Piper «{voice}» в {path.parent} (есть: {have}); скачать: scripts/fetch-models.sh piper {voice}; голоса: {PIPER_URL}")
        super().__init__(voice=voice, **kwargs)
        from piper import PiperVoice

        self._piper = PiperVoice.load(str(path))

    def _synth(self, text: str) -> tuple[bytes, int]:
        return b"".join(c.audio_int16_bytes for c in self._piper.synthesize(text)), self._piper.config.sample_rate


def local_voice(kind: str) -> tuple[TTSService, str]:
    """The speech service for HODOR_TTS=`kind`, and its name for the log."""
    if kind == "say":
        return SayTTSService(), f"macOS {SAY_VOICE}"
    if kind == "silero":
        tts = SileroTTSService()
        return tts, f"Silero {tts._speaker}"
    if kind == "piper":
        tts = PiperLocalTTSService()
        return tts, f"Piper {tts._settings.voice}"
    raise RuntimeError(f"HODOR_TTS={kind}: не знаю такого голоса; есть elevenlabs, silero, piper, say")
