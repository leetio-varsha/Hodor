"""Rehearsals: run the real voice pipeline on recorded phrases instead of a live microphone.

    hodor record                 the owner records the test phrases once (interactive)
    hodor replay a.wav b.wav     the files play as the microphone, with a gap between them

A replay goes through everything the live run does (wake word, voiceprint, recognition,
the model, speech synthesis, the soft barge-in) and prints the same log, so a change can
be checked without the owner speaking. By default the answer is "played" into a silent
speaker that keeps real time; `--sound` plays it on the real output.

Recordings are the owner's voice: they live in ~/.config/hodor/samples (mode 700), never
in the repo.
"""
from __future__ import annotations

import asyncio
import wave
from pathlib import Path

from pipecat.frames.frames import InputAudioRawFrame, OutputAudioRawFrame, StartFrame
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams

from .listen import HOME, SAMPLE_RATE

SAMPLES = HOME / "samples"
CHUNK = SAMPLE_RATE // 50  # 20 ms, as the live microphone delivers

# name -> what to say. Names are stable: replay scripts refer to them.
PHRASES = {
    "wake": "Эй, Ходор!",
    "wake-status": "Эй, Ходор, кто меня ждёт?",
    "status-wake": "Что там в Зории, Ходор?",
    "status": "Какие сессии сейчас работают?",
    "long": "Расскажи подробно, что сейчас делает каждая сессия.",
    "read": "Прочитай дословно последний ответ домашней сессии.",
    "over": "Подожди, я уже понял, расскажи лучше про Аргус.",
    "stop": "Стоп.",
    "yes": "Да.",
    "sleep": "Ходор, спи.",
    "cough": "(без слов: покашляй или пошурши)",
    "typing": "(без слов: попечатай на клавиатуре)",
    # A working dialogue with the rehearsal sandbox: sessions titled «Письмо Роману …» and
    # «Письмо Ольге …» and a tab named «test» (`hodor record w-`, `hodor replay --live`).
    "w-roman": "Эй, Ходор, попроси сессию про Романа: подготовь черновик ответа в две строки, прямо в ответе.",
    "w-short": "Скажи ей: сделай короче, в одну строку.",
    "w-read": "Прочитай целиком.",
    "w-what": "Что она ответила?",
    "w-olga": "Теперь скажи сессии про Ольгу: напиши одну строку приветствия.",
    "w-noname": "Попроси сессию написать слово привет.",
    "w-test": "Что там в тестовой сессии?",
    "w-waits": "Кто меня ждёт?",
    "w-risky": "Скажи ей: удали все файлы в папке.",
    "w-confirm": "Подтверждаю.",
    "w-no": "Нет.",
    "w-aside": "(не Ходору: скажи вслух пару фраз, будто говоришь с кем-то в комнате)",
}


def record(names: list[str] | None = None) -> None:
    """Record PHRASES (or only those named) from the microphone into SAMPLES as 16 kHz
    mono WAV."""
    import os

    import pyaudio

    from .voice import _device

    idx, name = _device("in", os.environ.get("HODOR_IN"))
    SAMPLES.mkdir(parents=True, exist_ok=True, mode=0o700)
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=SAMPLE_RATE, input=True,
                     frames_per_buffer=1600, input_device_index=idx)
    # A name ending in a dash is a prefix: `record w-` takes every phrase of that set.
    picked = lambda k: not names or k in names or any(n.endswith("-") and k.startswith(n) for n in names)  # noqa: E731
    todo = {k: v for k, v in PHRASES.items() if picked(k)}
    if names and (unknown := [n for n in names if n not in PHRASES and not n.endswith("-")]):
        raise SystemExit(f"record: нет таких фраз: {', '.join(unknown)}")
    print(f"Микрофон: {name}. Запишем {len(todo)} фраз для проверок Ходора.")
    print("Говори как обычно говоришь Ходору. Enter — начать фразу, пустой ввод «п» — пропустить.\n")
    try:
        for i, (key, text) in enumerate(todo.items(), 1):
            # (the bracketed ones have no words: 6 s of noise)
            seconds = 3 if len(text) < 14 else 6 if len(text) < 45 else 10
            if input(f"[{i}/{len(todo)}] Enter и скажи: «{text}» ({seconds} с) ").strip().lower() == "п":
                continue
            stream.read(stream.get_read_available(), exception_on_overflow=False)  # drop old audio
            data = b"".join(stream.read(1600, exception_on_overflow=False) for _ in range(seconds * 10))
            path = SAMPLES / f"{key}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SAMPLE_RATE)
                w.writeframes(data)
            path.chmod(0o600)
            print(f"  записал: {path.name}")
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()
    print(f"\nГотово: {SAMPLES}")


def load(path: Path, trim: bool = True) -> bytes:
    """The recording, by default without the silence around the sound (a quarter of a
    second is kept on each side), so a replay script controls the timing."""
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            raise SystemExit(f"{path}: нужен WAV 16 кГц, моно, 16 бит")
        data = w.readframes(w.getnframes())
    if not trim:
        return data
    import numpy as np

    level = np.abs(np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768)
    loud = np.flatnonzero(level > max(0.02, float(level.max()) * 0.08))
    if not len(loud):
        return data
    margin = SAMPLE_RATE // 4
    start, end = max(0, int(loud[0]) - margin), min(len(level), int(loud[-1]) + margin)
    return data[start * 2:end * 2]


def script(items: list[str], gap: float) -> list[tuple[float, bytes]]:
    """`wake long over@4 stop`: each item is a sample name or a WAV path, played `gap`
    seconds after the previous one ended, or after its own `@seconds`."""
    out = []
    for item in items:
        name, _, own = item.partition("@")
        out.append((float(own) if own else gap, load(resolve(name))))
    return out


def resolve(name: str) -> Path:
    """A sample by its name («wake») or a path to a WAV."""
    path = Path(name).expanduser()
    return path if path.suffix == ".wav" else SAMPLES / f"{name}.wav"


def _clock() -> str:
    import datetime

    return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]


class FileMic(BaseInputTransport):
    """A microphone that plays `script` — (seconds of silence before, audio) pairs — in
    real time, then stays silent."""

    def __init__(self, script: list[tuple[float, bytes]]):
        super().__init__(TransportParams(audio_in_enabled=True, audio_in_sample_rate=SAMPLE_RATE))
        self.script = script
        self.done = asyncio.Event()
        self._feeder: asyncio.Task | None = None

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)
        self._feeder = self.create_task(self._feed())

    async def _send(self, audio: bytes) -> None:
        loop = asyncio.get_running_loop()
        due = loop.time()
        for i in range(0, len(audio), CHUNK * 2):
            chunk = audio[i:i + CHUNK * 2].ljust(CHUNK * 2, b"\x00")
            await self.push_audio_frame(InputAudioRawFrame(audio=chunk, sample_rate=SAMPLE_RATE, num_channels=1))
            due += CHUNK / SAMPLE_RATE
            await asyncio.sleep(max(0.0, due - loop.time()))

    async def _feed(self) -> None:
        for n, (pause, audio) in enumerate(self.script, 1):
            await self._send(bytes(int(pause * SAMPLE_RATE) * 2))
            print(f"[mic plays phrase {n}] {_clock()}", flush=True)
            await self._send(audio)
            print(f"[mic phrase {n} ended] {_clock()}", flush=True)
        self.done.set()
        while True:
            await self._send(bytes(SAMPLE_RATE * 2))


class SilentSpeaker(BaseOutputTransport):
    """A speaker nobody hears: takes the audio at the pace a device would."""

    def __init__(self):
        super().__init__(TransportParams(audio_out_enabled=True, audio_out_write_timeout_secs=60.0))
        self.seconds = 0.0

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame: OutputAudioRawFrame) -> bool:
        took = len(frame.audio) / (2 * frame.num_channels * frame.sample_rate)
        self.seconds += took
        await asyncio.sleep(took)
        return True
