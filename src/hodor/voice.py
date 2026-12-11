"""Front end B: Hodor by voice through a Pipecat pipeline on this Mac.

  microphone -> ElevenLabs Scribe v2 Realtime (speech to text)
             -> Silero VAD + Smart Turn v3 (has Yuri finished his sentence?)
             -> Hodor core (gate + Claude on the subscription, core.py)
             -> ElevenLabs Flash (text to speech) -> headphones

Barge-in: when Yuri starts talking, whatever Hodor is saying stops.

Hodor sleeps until "Эй, Ходор" in Yuri's voice and answers only Yuri's voice (listen.py);
asleep, no audio leaves the Mac. `hodor voice --open` skips both (a quiet room only).
"Ходор, спи" puts him back to sleep.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InterruptionWorkerFrame,
    LLMContextFrame,
    TTSSpeakFrame,
    TTSStoppedFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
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
from pipecat.turns.user_start import TranscriptionUserTurnStartStrategy, VADUserTurnStartStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner

from . import herdr, secrets
from .announcer import Announcer
from . import credits
from .callstate import POLL_SECONDS, CallState
from .core import Hodor
from .fade import QUICK, Fader
from .focus import for_hodor, going_on, spoken_names  # noqa: F401 — spoken_names: imported from here by the tests
from .gate import Level, answer
from .listen import SAMPLE_RATE, Ear, Voice, verdict, words_besides_name

# Brian: deep, calm, multilingual. Any premade voice id works (HODOR_VOICE).
# George (ElevenLabs premade); the owner picked it by ear on 2026-12-10. `hodor voices` auditions.
VOICE = os.environ.get("HODOR_VOICE", "JBFqnCBsd6RMkjVDRZzb")
TTS_MODEL = os.environ.get("HODOR_TTS_MODEL", "eleven_flash_v2_5")
# Who speaks: "elevenlabs" (paid, a monthly allowance) or a voice made on this machine,
# free: "silero", "piper" or "say" (see local_tts.py). Recognition stays with ElevenLabs.
TTS = os.environ.get("HODOR_TTS", "elevenlabs")
# A short reply this soon after a turn verified as Yuri counts as "probably Yuri".
TRUST_SECONDS = 30.0
# Fillers before the phrase are common in speech: «Э-э-э, Ходор, спи».
_BYE = re.compile(
    r"^(?:(?:э+(?:-э+)*|эм+|ну|так|ладно|ок(?:ей)?)[\s,.!-]*)*"
    r"(?:ходор[,\s]+)?(спи|пока|отбой|выключайся)\W*$",
    re.IGNORECASE,
)
# Stop talking and drop what is in flight; handled here, before the model, from any voice
# that is not clearly someone else (stopping is the safe direction).
_STOP = re.compile(
    r"^(?:(?:э+(?:-э+)*|эм+|ну|так|ладно|ок(?:ей)?)[\s,.!-]*)*"
    r"(?:ходор[,\s]+)?(стоп|stop|стой|хватит|тихо|замолчи|помолчи|достаточно)\W*$",
    re.IGNORECASE,
)
# «Подожди»: stop talking and wait for what comes next, without asking the model.
_WAIT = re.compile(
    r"^(?:(?:э+(?:-э+)*|эм+|ну|так|ладно|ок(?:ей)?)[\s,.!-]*)*"
    r"(?:ходор[,\s]+)?(подожди|погоди|постой|секунду|секундочку|минутку|минуту)\W*$",
    re.IGNORECASE,
)
_SENTENCES = re.compile(r"[^.!?…]+")


def command_of(text: str) -> str | None:
    """"bye", "stop" or "wait" when the whole phrase is such commands, sentence by sentence
    («Стоп! Ходор, спи.» is one turn to recognition); None when it holds anything else."""
    found = set()
    for sentence in _SENTENCES.findall(text):
        sentence = sentence.strip(" ,;:-—")
        if not sentence or not words_besides_name(sentence):
            continue  # the name alone
        for name, pattern in (("bye", _BYE), ("stop", _STOP), ("wait", _WAIT)):
            if pattern.match(sentence):
                found.add(name)
                break
        else:
            return None
    return next((name for name in ("bye", "stop", "wait") if name in found), None)


_STOP_SENTENCE = re.compile(r"(?:^|[.!?…]\s*)(?:ходор[,\s]+)?(?:стоп|stop|стой|хватит|замолчи)\s*[.!?…]", re.IGNORECASE)


def strip_leading_stop(text: str) -> str:
    """The phrase without the stop sentences it begins with, when something follows them."""
    rest = text.strip()
    while True:
        m = re.match(r"[^.!?…]+[.!?…]+\s*", rest)
        if not m or not _STOP.match(m.group().strip()) or not rest[m.end():].strip():
            return rest
        rest = rest[m.end():]


def strip_keyterm_echo(text: str, terms: list[str], run: int = 4) -> str:
    """Recognition at times writes its own hint list into the transcript («…спи, отбой, стоп,
    Polaris, Поларис, Argus, Аргус…»). A run of `run` or more hints in a row is that echo,
    not speech, and goes."""
    known = {w.lower() for t in terms for w in re.split(r"[,\s]+", t) if w}
    parts = re.split(r"([,.!?…;]+\s*)", text)
    items = parts[0::2]
    is_term = [i.strip(" «»\"").lower() in known for i in items]
    drop = [False] * len(items)
    i = 0
    while i < len(items):
        if not is_term[i]:
            i += 1
            continue
        j = i
        while j < len(items) and (is_term[j] or not items[j].strip()):
            j += 1
        if sum(is_term[i:j]) >= run:
            drop[i:j] = [True] * (j - i)
        i = j
    kept = "".join(items[k] + (parts[2 * k + 1] if 2 * k + 1 < len(parts) else "")
                   for k in range(len(items)) if not drop[k])
    return kept.strip(" ,;")


# ElevenLabs closes the connection above 5 open synthesis contexts, and each spoken phrase
# is one context. Phrases wait in Hodor's own queue and at most this many are synthesizing.
MAX_TTS_IN_FLIGHT = 2
# A phrase whose end was never reported stops counting after this long.
TTS_STUCK_SECONDS = 20.0
# Speech rate used to guess how long queued speech plays (Russian TTS, letters a second).
LETTERS_PER_SECOND = 14
# After the name, «Да?» waits this long and is skipped when the owner keeps talking
# (the command came in the same breath).
GREET_DELAY = 0.6
NAME_DELAY = 0.4   # after a turn of the name alone: is he going on?
GREET_AGAIN = 2.5  # one «Да?» per call: the wake word and its transcript are the same call
SPEECH_PEAK = 0.05  # microphone level (0..1) above which the owner is still speaking
# Paused speech comes back by itself this long after the last voice in the microphone, when
# the turn has not decided its fate yet: turn detection may hold a turn open for 20 s.
RESUME_QUIET = 2.0
# News that arrives mid-conversation waits for a pause this long after Hodor's speech ends
# and the owner is quiet, then comes as one «кстати…».
NEWS_PAUSE = 1.5
# A phrase this soon after the wake word is for Hodor whatever it says.
FRESH_WAKE = 20.0
# After a question of his, any phrase this soon is the answer.
ANSWER_SECONDS = 25.0
# The conversation counts as ongoing this long after the owner last spoke.
CONVERSATION_SECONDS = 20.0


def news_phrase(items: list[str], after_call: bool = False) -> str:
    """Several held announcements as one natural sentence."""
    shown = items[:3]
    body = " ".join(shown)
    if len(items) > 3:
        body += f" И ещё {len(items) - 3} по сессиям."
    lead = "Пока ты был на звонке" if after_call else "Кстати, пока мы говорили"
    return f"{lead}: {body}"


def _device(kind: str, want: str | None) -> tuple[int | None, str]:
    """The PyAudio device for input or output: by name (HODOR_IN / HODOR_OUT, any part of
    it), else the system default as it is right now."""
    import pyaudio

    pa = pyaudio.PyAudio()
    try:
        key = "maxInputChannels" if kind == "in" else "maxOutputChannels"
        devices = [pa.get_device_info_by_index(i) for i in range(pa.get_device_count())]
        if want:
            for d in devices:
                if d[key] > 0 and want.lower() in d["name"].lower():
                    return int(d["index"]), d["name"]
            names = ", ".join(d["name"] for d in devices if d[key] > 0)
            raise SystemExit(f"no {kind}put device like {want!r}; there are: {names}")
        d = pa.get_default_input_device_info() if kind == "in" else pa.get_default_output_device_info()
        return int(d["index"]), d["name"]
    finally:
        pa.terminate()


# The audio devices as they are now. A separate process: PortAudio reads the list once
# per process, and a device that went away stays in ours.
_LIST_DEVICES = """
import os, pyaudio
os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
pa = pyaudio.PyAudio()
print("\\n".join(pa.get_device_info_by_index(i)["name"] for i in range(pa.get_device_count())))
"""
DEVICE_POLL = 4.0  # seconds between looks at the device list


def _start_again() -> None:
    """Replace this process with a fresh `hodor voice`: new audio streams, same terminal."""
    sys.stdout.flush()
    os.environ["HODOR_BACK"] = "1"
    os.execv(sys.executable, [sys.executable, *sys.argv])


def device_names() -> set[str] | None:
    """Names of the audio devices present, or None when the list could not be read.
    HODOR_DEVICE_LIST=<file> (a name per line) stands in for it, to rehearse headphones
    going away without taking them off."""
    fake = os.environ.get("HODOR_DEVICE_LIST")
    try:
        if fake:
            return {line.strip() for line in open(fake, encoding="utf-8") if line.strip()}
        out = subprocess.run([sys.executable, "-c", _LIST_DEVICES], capture_output=True, text=True, timeout=10)
        return set(out.stdout.splitlines()) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, subprocess.SubprocessError):
        return None


def gone(present: set[str] | None, *wanted: str) -> list[str]:
    """Which of the devices Hodor runs on are no longer there (none when unknown)."""
    return [] if present is None else [w for w in dict.fromkeys(wanted) if w not in present]


class _Door(FrameProcessor):
    """Before speech recognition: asleep, microphone audio stops here (Porcupine and Eagle
    hear it locally); awake, it goes on."""

    def __init__(self, ear: Ear | None, on_wake, on_stop, on_call=lambda: False):
        super().__init__()
        self.ear, self.on_wake, self.on_stop, self.on_call = ear, on_wake, on_stop, on_call

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame) and self.on_call():
            return  # a call is on: the microphone is the call's, Hodor hears nothing
        if self.ear and isinstance(frame, InputAudioRawFrame):
            event = self.ear.feed(frame.audio)
            if event == "wake":
                # What was said before the door opened goes to recognition first.
                for chunk in self.ear.replay():
                    await self.push_frame(
                        InputAudioRawFrame(audio=chunk, sample_rate=SAMPLE_RATE, num_channels=1), direction
                    )
                await self.on_wake()
            elif event == "stop":
                await self.on_stop()
            if not self.ear.awake:
                return
        await self.push_frame(frame, direction)


class _CommitGuard(FrameProcessor):
    """Between recognition and the turn aggregator. Recognition commits a phrase when the
    voice detector says the voice stopped. After a wake the phrase's start is replayed in a
    burst, so the detector reports the pause after «Эй, Ходор,» late, while the owner is
    already saying the rest: the commit cut it mid-word («кто мен-») and the rest was lost.
    A stop that arrives while the microphone is loud is stale and does not reach recognition;
    the real one follows when the phrase ends."""

    def __init__(self, ear: Ear | None):
        super().__init__()
        self.ear = ear

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if (self.ear and direction == FrameDirection.UPSTREAM and isinstance(frame, VADUserStoppedSpeakingFrame)
                and self.ear.peak_since(time.monotonic() - 0.15) > SPEECH_PEAK):
            if os.environ.get("HODOR_DEBUG"):
                print("[stale voice stop, no commit]", flush=True)
            return
        await self.push_frame(frame, direction)


class _Meter(FrameProcessor):
    """After TTS: reports each phrase whose synthesis finished, so the next may start."""

    def __init__(self, on_done):
        super().__init__()
        self.on_done = on_done

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, TTSStoppedFrame):
            await self.on_done()


class _Sink(FrameProcessor):
    """Stands where an LLM service would: Hodor answers through events, not frames, so
    the aggregator's context frames stop here; everything else passes on. It also reports
    a voice in the microphone starting and stopping (the aggregator's voice detector)."""

    def __init__(self, on_voice=None):
        super().__init__()
        self.on_voice = on_voice

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame):
            return
        if self.on_voice and isinstance(frame, (VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            self.on_voice(isinstance(frame, VADUserStartedSpeakingFrame))
        await self.push_frame(frame, direction)


async def run(
    open_mic: bool = False,
    script: list[tuple[float, bytes]] | None = None,
    sound: bool = False,
    tail: float = 25.0,
    live: bool = False,
) -> None:
    """The live voice loop; with `script`, a rehearsal: those recordings play as the
    microphone (see rehearsal.py), the run ends `tail` seconds after the last one, and
    the announcer stays off so the log holds only the rehearsal. A `live` rehearsal runs
    the announcer too: it sends for real, inside the sandbox (herdr.ONLY)."""
    if not os.environ.get("HODOR_DEBUG"):
        # Pipecat logs every frame link and turn event at DEBUG; a normal run keeps the
        # conversation (what was heard, what Hodor said and did) and real problems.
        import sys

        from loguru import logger

        logger.remove()
        logger.add(sys.stderr, level="WARNING")
    key = secrets.get("ELEVENLABS_API_KEY")
    ear = None if open_mic else Ear()
    rehearsal = script is not None

    in_idx, in_name = (None, "запись") if rehearsal else _device("in", os.environ.get("HODOR_IN"))
    out_idx, out_name = (None, "без звука") if rehearsal and not sound else _device("out", os.environ.get("HODOR_OUT"))
    print(f"[audio] микрофон: {in_name}; звук: {out_name}", flush=True)
    if "speaker" in out_name.lower() or "динамик" in out_name.lower():
        print("[audio] звук идёт в динамики: микрофон будет слышать Ходора. Лучше наушники.", flush=True)
    if rehearsal and not sound:
        from .rehearsal import FileMic, SilentSpeaker

        mic, speaker = FileMic(script), SilentSpeaker()
    else:
        transport = LocalAudioTransport(LocalAudioTransportParams(
            audio_in_enabled=not rehearsal, audio_out_enabled=True, audio_in_sample_rate=SAMPLE_RATE,
            input_device_index=in_idx, output_device_index=out_idx,
            # A soft barge-in holds the device write while the owner talks (fade.MAX_PAUSE).
            audio_out_write_timeout_secs=60.0))
        speaker = transport.output()
        if rehearsal:
            from .rehearsal import FileMic

            mic = FileMic(script)
        else:
            mic = transport.input()
    fader = Fader()
    fader.attach(speaker)
    try:
        seen = []
        seen = await herdr.sessions()
        # Spaces first (they are said most), then what tells the sessions of one space apart.
        session_names = spoken_names(sorted({s.space for s in seen if s.space})
                                     + sorted({s.name.split(", ", 1)[1] for s in seen if ", " in s.name}))
    except Exception:  # noqa: BLE001 — recognition works without the hints
        session_names = []
    # Without these Scribe heard «Ходор, спи» as English "Hodder's P." and «в Зории» as «за ария».
    keyterms = ["Ходор", "Ходор, спи", "спи", "отбой", "стоп", "сессия", "сессии", *session_names]
    stt = ElevenLabsRealtimeSTTService(
        api_key=key, settings=ElevenLabsRealtimeSTTService.Settings(
            language=Language.RU,
            keyterms=keyterms,
        )
    )
    if TTS != "elevenlabs":
        from .local_tts import local_voice

        tts, voice_name = local_voice(TTS)
        print(f"[tts] голос этого компьютера: {voice_name} (без лимита и оплаты)", flush=True)
    else:
        tts = ElevenLabsTTSService(
            api_key=key,
            settings=ElevenLabsTTSService.Settings(voice=VOICE, model=TTS_MODEL, language=Language.RU),
        )
    # Default turn strategies: VAD/transcription start the turn, Smart Turn v3 ends it.
    # Pipecat's own barge-in cuts the audio mid-word; interruptions are off and Hodor fades,
    # pauses and decides himself (see fade.py and _turn below).
    user = LLMUserAggregator(LLMContext(), params=LLMUserAggregatorParams(
        # The default min_volume (0.6) is deaf to the owner's short quiet words: «стоп» and
        # «да» from his samples raised no voice event at all, so «стоп» over an answer waited
        # 8 s for the next phrase. At 0.35 both are caught and keyboard noise still is not.
        vad_analyzer=SileroVADAnalyzer(params=VADParams(min_volume=0.35)),
        # A turn that opened on a transcript with no voice ends by this timeout alone.
        user_turn_stop_timeout=3.0,
        user_turn_strategies=UserTurnStrategies(start=[
            VADUserTurnStartStrategy(enable_interruptions=False),
            TranscriptionUserTurnStartStrategy(enable_interruptions=False),
        ]),
    ))

    async def on_wake():
        print(f"[wake, voice {ear.last_wake_score:.2f}]" if ear and ear.last_wake_score is not None else "[wake]", flush=True)
        if words_besides_name(ear.wake_heard):
            print(f"[wake with a command] {ear.wake_heard}", flush=True)
            return  # «прочитай ответ, Ходор»: the phrase is the command, no «Да?»
        asyncio.create_task(greet(GREET_DELAY))

    greeted = {"at": 0.0}

    async def greet(delay: float) -> None:
        """«Да?» to the name said alone, unless the owner is going on with a phrase. Asked
        for by the wake word and again by a turn that held nothing but the name: the wake
        word often comes while he is still saying it, and silence in return reads as
        «Hodor does not hear me» (the owner's first run from the switch, 2026-12-11: five
        «Эй, Ходор», no answer)."""
        await asyncio.sleep(delay)
        if ear.peak_since(time.monotonic() - 0.35) > SPEECH_PEAK:
            return  # still talking: the phrase, or the turn that ends it, decides
        answering = turn["task"] is not None and not turn["task"].done()
        speaking = fader.playing or speech_q or flight["n"]
        if answering or speaking or hodor.pending or time.monotonic() - greeted["at"] < GREET_AGAIN:
            return
        greeted["at"] = time.monotonic()
        await say("Да?")

    async def on_stop_word():
        """«Стоп» heard by the local recognizer, well before the cloud's transcript of it:
        asleep it stops an announcement, awake the answer in flight."""
        if fader.playing or speech_q or flight["n"] or (turn["task"] and not turn["task"].done()):
            print("[stop, heard locally]", flush=True)
            await drop_turn()
            turn["text"] = ""
        if hodor.pending:  # as the cloud's «стоп» does: an action waiting for a «да» is off
            await hodor.hear("стоп", voice=Voice.SHORT.value)

    door = _Door(ear, on_wake, on_stop_word, on_call=lambda: quiet["on"])
    async def on_phrase_done():
        flight["n"] = max(0, flight["n"] - 1)
        await pump()

    pipeline = Pipeline([
        mic, door, stt, _CommitGuard(ear), user, _Sink(lambda on: on_voice(on)), tts, _Meter(on_phrase_done), speaker,
    ])
    # Asleep, no frames move and that is fine: no idle timeout, Ctrl+C or the Herdr toggle ends it.
    worker = PipelineWorker(pipeline, idle_timeout_secs=None)

    speech_until = [0.0]  # when the speech queued so far should finish playing (guess)

    speech_q: deque[str] = deque()  # phrases waiting for a free synthesis slot
    flight = {"n": 0, "last": 0.0}  # phrases being synthesized, and when the last one left

    def owner_talking() -> bool:
        """Someone is in the middle of a phrase right now, by the voice detector. The turn
        flag is no guide: a turn may open on a stray transcript (keyboard noise) and stay
        open for 20 s."""
        return talk["voice"]

    def on_voice(on: bool) -> None:
        """A voice in the microphone started or stopped. Starting over Hodor's speech, it
        fades him out and holds; whose voice it was, and so whether the speech is dropped
        or resumed, is known when the phrase ends (_turn) or by silence (pump_watch)."""
        talk["voice"], talk["voice_at"] = on, time.monotonic()
        if on and fader.playing and fader.target != 0.0:
            print("[duck]", flush=True)
            talk["ducked"] = True
            fader.duck()

    async def pump() -> None:
        """Hand queued phrases to TTS, never more than MAX_TTS_IN_FLIGHT at a time, and not
        while the owner is still talking: an answer does not start over his words."""
        if owner_talking() and not fader.playing:
            return
        if flight["n"] and time.monotonic() - flight["last"] > TTS_STUCK_SECONDS:
            flight["n"] = 0
        if speech_q and not tts.is_usable:
            # Pipecat writes the service off after 3 silent phrases and it stays mute
            # until told otherwise; the connection itself reconnects on its own.
            print("[tts] озвучка была отключена после сбоя, включаю снова", flush=True)
            await tts.set_usable(True)
        while speech_q and flight["n"] < MAX_TTS_IN_FLIGHT:
            flight["n"] += 1
            flight["last"] = time.monotonic()
            await worker.queue_frame(TTSSpeakFrame(speech_q.popleft()))

    def drop_speech() -> None:
        speech_q.clear()
        flight["n"] = 0
        speech_until[0] = 0.0

    async def pump_watch() -> None:
        """Unsticks the queue if a phrase's end never arrives."""
        while True:
            await asyncio.sleep(0.3)
            if speech_q:
                await pump()
            if fader.stuck:
                print("[pause too long, dropping the speech]", flush=True)
                await hush()
            elif talk["ducked"] and not talk["voice"] and time.monotonic() - talk["voice_at"] > RESUME_QUIET:
                print("[nobody went on]", flush=True)
                let_go()

    async def announce(text: str) -> None:
        """Speak without touching the awake state (the announcer talks to a sleeping Hodor)."""
        if quiet["on"]:
            hold(text, "call")  # nothing is said into a call; it is told afterwards
            return
        print(f"Ходор: {text}", flush=True)
        talk["asked"] = text.rstrip().endswith("?")
        now = time.monotonic()
        speech_until[0] = max(now, speech_until[0]) + len(text) / LETTERS_PER_SECOND
        speech_q.append(text)
        await pump()

    turn = {"task": None, "text": "", "spoke": False}
    # A Tiho call: Hodor says nothing and hears nothing until it ends (callstate.py).
    calls = CallState()
    quiet = {"on": False, "was_awake": False, "held": False}
    talk = {"user_speaking": False, "last_user": 0.0, "turn_from": 0.0, "voice": False, "voice_at": 0.0, "ducked": False,
            "asked": False}

    def addressed(text: str, voice: Voice = Voice.YURI) -> bool:
        """Whether a phrase heard while awake is for Hodor. Right after the wake word, with
        his name in it, in answer to his question, or going on with what was just said, it
        is. Later in the awake time the owner may be talking to someone else: then it must
        read as a phrase for Hodor."""
        now = time.monotonic()
        if not ear or re.search(r"ходор", text, re.IGNORECASE):
            return True
        reads_as_his = lambda: for_hodor(text, hodor.sessions_seen or seen, hodor.current_focus())  # noqa: E731
        sure = voice is Voice.YURI
        p = hodor.pending
        if p and not sure:
            # An action waits for «да», and the voice may be someone else's (a video in the
            # room scored 0.46 and twice cancelled the owner's send as «заговорил о
            # другом»): from such a voice only an answer counts, or a phrase for Hodor.
            return answer(text, p.level) != "other" or answer(text, Level.ASK) != "other" or reads_as_his()
        if p:
            return True
        if now - ear.wake_from < FRESH_WAKE or (talk["asked"] and now < speech_until[0] + ANSWER_SECONDS):
            return True
        busy = turn["task"] is not None and not turn["task"].done()
        if sure and going_on(min(now, talk["turn_from"]), busy=busy, last_phrase=last_phrase[0],
                             speech_end=speech_until[0]):
            return True
        return reads_as_his()
    last_phrase = [float("-inf")]  # when the owner's last phrase to Hodor was taken
    held: list[str] = []
    courier: list[asyncio.Task | None] = [None]

    def in_conversation() -> bool:
        now = time.monotonic()
        return (
            # (a turn that started and never stopped must not hold news forever)
            talk["user_speaking"] and now - talk["last_user"] < 15
            or (turn["task"] is not None and not turn["task"].done())
            or now - talk["last_user"] < CONVERSATION_SECONDS and now < speech_until[0] + NEWS_PAUSE
        )

    async def deliver_held() -> None:
        """Wait for a natural pause in the conversation, then say what happened meanwhile."""
        while held:
            await asyncio.sleep(0.3)
            if quiet["on"] or in_conversation():
                continue
            items = list(dict.fromkeys(held))
            held.clear()
            after_call, quiet["held"] = quiet["held"], False
            await announce(news_phrase(items, after_call))

    def hold(text: str, why: str) -> None:
        print(f"[held, {why}] {text}", flush=True)
        held.append(text)
        if why == "call":
            quiet["held"] = True
        if courier[0] is None or courier[0].done():
            courier[0] = asyncio.create_task(deliver_held())

    async def news(text: str, s: herdr.Session | None = None) -> None:
        """From the announcer: said at once when no one is talking, else held for a pause.
        The session in focus is not announced: its reply is told (tell_reply)."""
        focus = hodor.current_focus()
        if s is not None and s.state == "done" and focus and focus.address == s.address:
            asyncio.create_task(tell_reply(s))
            return
        if quiet["on"] or not in_conversation():
            if s is not None and not quiet["on"]:
                hodor.note_announced(s)  # «прочитай» right after it is about this session
            await announce(text)  # (on a call, announce holds it)
            return
        hold(text, "talking")

    async def tell_reply(s: herdr.Session) -> None:
        """The session the owner is talking with has answered: wait for a pause, then tell
        its reply as a turn of the conversation (a «стоп» or a new phrase cuts it), and
        listen for a while after it without the wake word."""
        while quiet["on"] or in_conversation():
            await asyncio.sleep(0.3)
        print(f"[focus reply] {s.name}", flush=True)

        async def tell() -> None:
            try:
                if ear:
                    ear.keep_awake()
                await hodor.report(s)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 — one bad report does not end the session
                print(f"[error] {e!r}", flush=True)
                await announce(f"{s.name}: готово.")

        turn.update(text="", spoke=False)
        turn["task"] = asyncio.create_task(tell())

    async def credits_watch() -> None:
        """Keep an eye on the month's ElevenLabs allowance: the figure goes to the log and
        to the model, and crossing a threshold is said aloud, once."""
        while True:
            try:
                c = await asyncio.to_thread(credits.fetch, key)
                hodor.credits = c.line()
                print(f"[credits] {c.used}/{c.limit} ({c.percent}%), {credits.days(c.days_left)} до обновления", flush=True)
                warned = credits.load_warned(c)
                due = credits.warning(c, warned)
                if due:
                    credits.save_warned(c, warned + [due[0]])
                    await news(due[1])
            except Exception as e:  # noqa: BLE001 — the counter is a courtesy, not a dependency
                print(f"[credits] {e!r}", flush=True)
            await asyncio.sleep(credits.CHECK_SECONDS)

    away = {"on": False, "back": False}

    async def device_watch() -> None:
        """The headphones went away (taken off, out of range, switched off): the streams
        to them are dead, and Hodor would go on «speaking» into nothing, deaf, and paying
        for the speech (the owner's live run, 2026-12-11: three announcements nobody
        heard). Go quiet at once; when they are back, start again on fresh streams."""
        seen_back = 0
        while True:
            await asyncio.sleep(DEVICE_POLL)
            missing = gone(await asyncio.to_thread(device_names), in_name, out_name)
            if missing and not away["on"]:
                print(f"[audio] пропало устройство ({', '.join(missing)}): молчу и жду его", flush=True)
                away["on"] = quiet["on"] = True
                await herdr.mark("waiting")
                await drop_turn()
                if ear:
                    ear.sleep()
            elif away["on"] and not missing:
                seen_back += 1
                if seen_back >= 2:  # Bluetooth settles for a moment
                    print("[audio] устройство вернулось: запускаюсь заново", flush=True)
                    away["back"] = True
                    # The conversation goes on after a short absence: the session he was
                    # talking with stays the one (a long absence has let the focus go).
                    kept = hodor.current_focus()
                    if kept:
                        os.environ["HODOR_BACK_FOCUS"] = json.dumps(
                            {"address": kept.address, "name": kept.name, "noted": kept.noted, "waiting": kept.waiting})
                    # Should the pipeline not let go of the dead streams, start again anyway.
                    threading.Timer(15.0, _start_again).start()
                    await worker.cancel()
                    return
            else:
                seen_back = 0

    async def call_watch() -> None:
        """Go quiet when Tiho reports a call, and come back as he was when it ends."""
        while True:
            await asyncio.sleep(POLL_SECONDS)
            if away["on"]:
                continue  # device_watch holds the silence
            on = await asyncio.to_thread(calls.quiet)
            if on and not quiet["on"]:
                print("[call] звонок: молчу и не слушаю", flush=True)
                quiet["was_awake"] = bool(ear and ear.awake)
                quiet["on"] = True
                await drop_turn()  # the answer in flight and whatever is being said
            elif not on and quiet["on"]:
                print("[call] звонок закончился: возвращаюсь", flush=True)
                quiet["on"] = False
                if ear:
                    ear.keep_awake() if quiet["was_awake"] else ear.sleep()

    async def say(text: str) -> None:
        """Hodor answering: he stays awake until a while after his speech has played, so a
        «стоп» during a long answer still reaches him."""
        turn["spoke"] = True
        await announce(text)
        if ear and ear.awake:
            ear.keep_awake(extra=speech_until[0] - time.monotonic())

    async def hush() -> None:
        """Drop the speech: a quick fade, then everything playing and queued goes."""
        talk["ducked"] = False
        drop_speech()
        if fader.playing and not fader.paused:
            fader.duck(QUICK)
            await asyncio.sleep(QUICK + 0.05)
        # The worker turns this into an InterruptionFrame at the head of the pipeline;
        # safe to send from any task.
        await worker.queue_frame(InterruptionWorkerFrame(), FrameDirection.UPSTREAM)
        await asyncio.sleep(0.1)  # the output queue empties before the volume comes back
        fader.reset()

    def let_go() -> None:
        """The owner was not talking to Hodor after all: carry on where the speech paused."""
        if talk["ducked"]:
            talk["ducked"] = False
            print("[resume]", flush=True)
            fader.resume()

    async def drop_turn() -> None:
        """Cancel the answer in flight: its model call, and its speech."""
        task = turn["task"]
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await hodor.interrupt()
        await hush()

    hodor = Hodor(say)
    if kept := os.environ.pop("HODOR_BACK_FOCUS", None):
        hodor.restore_focus(**json.loads(kept))

    async def spoken() -> None:
        """Returns when what Hodor has said so far has been played (or dropped)."""
        await asyncio.sleep(0.3)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and (speech_q or flight["n"] or fader.playing):
            await asyncio.sleep(0.1)

    hodor.spoken = spoken

    async def handle(text: str, voice: Voice) -> None:
        print(f"Ты ({voice.value}): {text}", flush=True)
        if command_of(text) == "bye":
            await say("Сплю.")
            if ear:
                ear.sleep()
            return
        try:
            await hodor.hear(text, voice=voice.value)
            if ear:
                ear.keep_awake()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # keep the session alive on one bad turn
            print(f"[error] {e!r}", flush=True)
            await say("Что-то сломалось, повтори.")

    async def start_turn(text: str, voice: Voice) -> None:
        busy = turn["task"] is not None and not turn["task"].done()
        # The owner spoke: the answer in flight is stale and the speech left of it goes.
        # A turn cancelled before the model finished leaves no trace in the conversation, so
        # its words travel with the new phrase: «Скажи тестовой сессии.» + «Удали файлы.»
        # is one thought split by turn detection, and a correction needs what it corrects.
        # Not when that turn already queued an action: repeating its words would queue it again.
        merge = busy and not hodor.pending
        await drop_turn()
        command = command_of(text)
        if command is None and _STOP_SENTENCE.search(text):
            if hodor.pending:
                command = "stop"  # «Стоп. …» with an action waiting: cancel, whatever follows
            else:
                # A lone «стоп» already acted on locally sticks to the next phrase in the
                # cloud's transcript («Стоп! Что там с Зорией?»): the question is what is left.
                text = strip_leading_stop(text)
        if command == "stop":
            print(f"[stop] {text}", flush=True)
            turn["text"] = ""
            if hodor.pending:  # «стоп» also cancels an action waiting for confirmation
                await hodor.hear("стоп", voice=Voice.SHORT.value)
            return
        if command == "wait":
            print(f"[wait] {text}", flush=True)  # quiet now; what follows is a new phrase
            turn["text"] = ""
            if hodor.pending:  # with an action waiting, «подожди» cancels it, as the gate says
                await hodor.hear("подожди", voice=Voice.SHORT.value)
            if ear:
                ear.keep_awake()
            return
        if merge:
            text = f"{turn['text']} {text}".strip()
            print(f"[merged] {text}", flush=True)
        turn.update(text=text, spoke=False)
        last_phrase[0] = time.monotonic()
        turn["task"] = asyncio.create_task(handle(text, voice))

    last_yuri = [0.0]

    @user.event_handler("on_user_turn_started")
    async def _turn_started(*_args):
        if not talk["user_speaking"]:
            talk["turn_from"] = time.monotonic()
        talk["user_speaking"] = True
        talk["last_user"] = time.monotonic()

    @user.event_handler("on_user_turn_stopped")
    async def _turn(_agg, _strategy, message):
        talk["user_speaking"] = False
        talk["last_user"] = time.monotonic()
        if not (message and message.content and message.content.strip()):
            let_go()  # a noise, not words
            return
        text = strip_keyterm_echo(message.content.strip(), keyterms)
        if not text:
            let_go()
            return
        command = command_of(text) is not None
        if ear and not command and not words_besides_name(text):
            # The wake phrase replayed to recognition, or the name said over Hodor's speech:
            # the owner is about to go on, so paused speech stays paused (pump_watch resumes
            # it if nothing follows).
            print(f"[just the name] {text}", flush=True)
            asyncio.create_task(greet(NAME_DELAY))
            return
        voice = Voice.YURI
        if ear:
            # The turn's audio: estimated from the transcript (~12 letters a second) plus the
            # time recognition and turn detection take; the turn-start event comes too late.
            # Turn detection may also end the turn seconds after the last word, and a phrase
            # that began with the name was partly said before the door opened: the window
            # reaches back to whichever start is earliest.
            now = time.monotonic()
            since = min(now - (len(text) / 12 + 1.5), talk["turn_from"] - 1.0)
            if now - ear.wake_from < 10:
                since = min(since, ear.wake_from)
            score = ear.score(since=since)
            voice = verdict(score)
            if voice is Voice.YURI:
                last_yuri[0] = now
            elif voice is Voice.SHORT and now - last_yuri[0] < TRUST_SECONDS:
                voice = Voice.UNSURE  # a short reply right after a verified turn
            if voice is Voice.OTHER:
                print(f"[ignored, not Yuri: {score:.2f}] {text}", flush=True)
                let_go()
                return
            if voice is Voice.SHORT and not command and not hodor.pending:
                print(f"[ignored, too short to verify] {text}", flush=True)
                let_go()
                return
            print(f"[voice {'-' if score is None else f'{score:.2f}'} -> {voice.value}]", flush=True)
        if not command and not addressed(text, voice):
            print(f"[not for Hodor] {text}", flush=True)
            let_go()
            return
        await start_turn(text, voice)

    @worker.event_handler("on_pipeline_started")
    async def _started(_w, _frame):
        print("Ходор спит. Разбудить: «Эй, Ходор»." if ear else "Ходор слушает всех (--open).", flush=True)
        await herdr.mark("")
        if os.environ.pop("HODOR_BACK", None):
            await announce("Я снова на связи.")

    await hodor.start()
    async def end_rehearsal() -> None:
        await mic.done.wait()
        await asyncio.sleep(tail)
        print("[rehearsal over]", flush=True)
        await worker.cancel()

    announcer = Announcer(news)
    announcer.always = lambda s: bool((f := hodor.current_focus()) and f.address == s.address)
    watcher = asyncio.create_task(end_rehearsal() if rehearsal else announcer.run())
    live_news = asyncio.create_task(announcer.run()) if rehearsal and live else None
    pumper = asyncio.create_task(pump_watch())
    caller = asyncio.create_task(call_watch())
    counter = None if rehearsal else asyncio.create_task(credits_watch())
    devices = None if rehearsal else asyncio.create_task(device_watch())
    try:
        await WorkerRunner(handle_sigint=True).run(worker)
    finally:
        if devices:
            devices.cancel()
        watcher.cancel()
        if live_news:
            live_news.cancel()
        pumper.cancel()
        caller.cancel()
        if counter:
            counter.cancel()
        await hodor.stop()
        if ear:
            ear.close()
        if away["back"]:
            _start_again()
