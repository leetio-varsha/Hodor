"""Front end B: Hodor by voice through a Pipecat pipeline on this Mac.

  microphone -> ElevenLabs Scribe v2 Realtime (speech to text)
             -> Silero VAD + Smart Turn v3 (has Yuri finished his sentence?)
             -> Hodor core (gate + Claude on the subscription, core.py)
             -> ElevenLabs Flash (text to speech) -> headphones

Barge-in: when Yuri starts talking, whatever Hodor is saying stops.
A session ends after HODOR_IDLE seconds without speech (default 300), or when Yuri says
"Ходор, спи" / "пока". The wake word comes later; until then a session is started by hand.
"""
from __future__ import annotations

import asyncio
import os
import re

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import EndFrame, Frame, LLMContextFrame, TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMUserAggregator,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.elevenlabs.stt import ElevenLabsRealtimeSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.transcriptions.language import Language
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from pipecat.workers.runner import WorkerRunner

from . import secrets
from .announcer import Announcer
from .core import Hodor

# Brian: deep, calm, multilingual. Any premade voice id works (HODOR_VOICE).
VOICE = os.environ.get("HODOR_VOICE", "nPczCjzI2devNBz1zQrb")
TTS_MODEL = os.environ.get("HODOR_TTS_MODEL", "eleven_flash_v2_5")
IDLE = float(os.environ.get("HODOR_IDLE", "300"))
_BYE = re.compile(r"^(ходор[,\s]+)?(спи|пока|отбой|хватит|выключайся)\W*$", re.IGNORECASE)


class _Sink(FrameProcessor):
    """Stands where an LLM service would: Hodor answers through events, not frames, so
    the aggregator's context frames stop here; everything else passes on."""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame):
            return
        await self.push_frame(frame, direction)


async def run() -> None:
    key = secrets.get("ELEVENLABS_API_KEY")

    transport = LocalAudioTransport(LocalAudioTransportParams(audio_in_enabled=True, audio_out_enabled=True))
    stt = ElevenLabsRealtimeSTTService(
        api_key=key, settings=ElevenLabsRealtimeSTTService.Settings(language=Language.RU)
    )
    tts = ElevenLabsTTSService(
        api_key=key,
        settings=ElevenLabsTTSService.Settings(voice=VOICE, model=TTS_MODEL, language=Language.RU),
    )
    # Default turn strategies: VAD/transcription start the turn, Smart Turn v3 ends it.
    user = LLMUserAggregator(LLMContext(), params=LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer()))

    pipeline = Pipeline([transport.input(), stt, user, _Sink(), tts, transport.output()])
    worker = PipelineWorker(pipeline, idle_timeout_secs=IDLE)

    async def say(text: str) -> None:
        print(f"Ходор: {text}", flush=True)
        await worker.queue_frame(TTSSpeakFrame(text))

    hodor = Hodor(say)
    lock = asyncio.Lock()  # one utterance at a time, in order

    async def handle(text: str) -> None:
        async with lock:
            print(f"Ты: {text}", flush=True)
            if _BYE.match(text.strip()):
                await say("Сплю.")
                await worker.queue_frame(EndFrame())
                return
            try:
                await hodor.hear(text)
            except Exception as e:  # keep the session alive on one bad turn
                print(f"[error] {e!r}", flush=True)
                await say("Что-то сломалось, повтори.")

    @user.event_handler("on_user_turn_stopped")
    async def _turn(_agg, _strategy, message):
        if message and message.content and message.content.strip():
            asyncio.create_task(handle(message.content))

    @worker.event_handler("on_pipeline_started")
    async def _started(_w, _frame):
        await say("Ходор слушает.")

    await hodor.start()
    watcher = asyncio.create_task(Announcer(say).run())
    try:
        await WorkerRunner(handle_sigint=True).run(worker)
    finally:
        watcher.cancel()
        await hodor.stop()
