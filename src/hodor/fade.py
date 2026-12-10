"""A soft barge-in: when the owner starts talking over Hodor, his voice fades out and the
playback pauses instead of being cut mid-word. If it was not the owner after all (a cough,
another voice, noise), the speech fades back in from where it stopped; if it was, the
rest is dropped.

Works on the output transport's `write_audio_frame`, so it shapes the audio at the moment
it is played, not when it was synthesized (synthesis runs far ahead of playback).
"""
from __future__ import annotations

import asyncio
import time

import numpy as np

FADE_OUT = 0.35  # seconds from full volume to silence when the owner starts speaking
FADE_IN = 0.2    # seconds back to full volume after a false alarm
# The fade before a «стоп» or a dropped answer. As long as the barge-in fade: at 0.12 s the
# owner heard a cut, not a fade (a «стоп» is often too quiet to start the barge-in fade first).
QUICK = 0.35
# A pause must end well before the transport's write timeout (voice.py sets that to 60 s).
MAX_PAUSE = 30.0


class Fader:
    def __init__(self) -> None:
        self.gain = 1.0
        self.target = 1.0
        self.seconds = FADE_OUT
        self._run = asyncio.Event()
        self._run.set()
        self.last_write = 0.0
        self.paused_at: float | None = None
        self._mute_held = False

    @property
    def paused(self) -> bool:
        return not self._run.is_set()

    @property
    def playing(self) -> bool:
        """Audio went to the device within the last moment, or is held in a pause."""
        return self.paused or time.monotonic() - self.last_write < 0.3

    @property
    def stuck(self) -> bool:
        return self.paused_at is not None and time.monotonic() - self.paused_at > MAX_PAUSE

    def duck(self, seconds: float = FADE_OUT) -> None:
        """Fade to silence, then hold the playback where it is."""
        self.target, self.seconds = 0.0, seconds

    def resume(self) -> None:
        """Fade back in and carry on from the paused point."""
        self.target, self.seconds = 1.0, FADE_IN
        self.paused_at = None
        self._run.set()

    def reset(self) -> None:
        """Full volume for whatever is said next (after the old speech was dropped). The one
        chunk a pause was holding in the device write belongs to the old speech: silence it."""
        self._mute_held = self.paused
        self.gain = self.target = 1.0
        self.paused_at = None
        self._run.set()

    def shape(self, audio: bytes, rate: int, channels: int = 1) -> bytes:
        """One chunk on its way to the device, with the current ramp applied."""
        self.last_write = time.monotonic()
        if self.gain == 1.0 and self.target == 1.0:
            return audio
        samples = np.frombuffer(audio, dtype="<i2").astype(np.float32)
        frames = len(samples) // channels
        if frames == 0:
            return audio
        step = (frames / rate) / self.seconds
        end = max(self.target, self.gain - step) if self.target < self.gain else min(self.target, self.gain + step)
        ramp = np.repeat(np.linspace(self.gain, end, frames, dtype=np.float32), channels)
        self.gain = float(end)
        if self.gain == 0.0 and self.target == 0.0:
            self._run.clear()
            self.paused_at = self.last_write
        return (samples[: frames * channels] * ramp).astype("<i2").tobytes()

    def attach(self, output) -> None:
        """Wrap the output transport's device write."""
        write = output.write_audio_frame

        async def shaped(frame):
            await self._run.wait()
            if self._mute_held:
                self._mute_held = False
                frame.audio = bytes(len(frame.audio))
            audio = self.shape(frame.audio, frame.sample_rate, frame.num_channels)
            if audio is not frame.audio:
                frame.audio = audio
            return await write(frame)

        output.write_audio_frame = shaped
