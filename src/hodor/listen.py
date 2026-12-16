"""Who Hodor listens to: the wake word, and only the owner's voice. All of it runs on this Mac.

Asleep, the microphone's audio stops here: nothing reaches Scribe or Claude, and a small
Russian streaming recognizer (sherpa-onnx, Vosk small ru, int8) transcribes it locally and
wakes on the word «Ходор». An English keyword spotter was tried first and dropped: it heard
"Hey Hodor" as "holder" / "hotter" and missed the Russian «Эй, Ходор». The wake phrase must also be in the
owner's voice: a speaker embedding (WeSpeaker CAM++, ONNX) compared with the voiceprint made by
`hodor enroll`. Awake, audio goes on to speech recognition, and each finished turn is
scored again: someone else's voice is ignored, an unsure score raises the confirmation
level. Hodor falls asleep after AWAKE_SECONDS without a turn from the owner.

The voiceprint decides whom Hodor listens to, not what is allowed: a recording or a cloned
voice can pass it. The gate's code word still guards the dangerous actions.

Models (official k2-fsa/sherpa-onnx releases, fetched by scripts/fetch-models.sh) live in
~/.config/hodor/models:
  asr-ru/  sherpa-onnx-streaming-zipformer-small-ru-vosk-int8-2025-08-16  (release asr-models)
  wespeaker_en_voxceleb_CAM++.onnx                             (release speaker-recongition-models)
"""
from __future__ import annotations

import os
import time
import re
from collections import deque
from enum import Enum
from pathlib import Path

import numpy as np

HOME = Path(os.environ.get("HODOR_HOME", Path.home() / ".config" / "hodor"))
MODELS = HOME / "models"
PROFILE = HOME / "voice.npy"
SAMPLE_RATE = 16000
AWAKE_SECONDS = float(os.environ.get("HODOR_AWAKE", "40"))
# Cosine similarity of a whole turn to the voiceprint. Below LOW: not the owner. Between:
# probably the owner, ask first. Set with the owner on 2026-12-11, for the profile rebuilt that day from
# his enrolment phrases and 17 of his recordings (23 rows). Measured on those recordings,
# leave-one-out, whole phrases and 2 s pieces: he is "sure" 91% of the time and "unsure"
# 7% here; 96% / 2% at the 0.35 / 0.45 used while debugging; 87% / 9% (4% rejected) at
# 0.45 / 0.55. 21 synthetic voices never scored above 0.27, a cough and typing ~0. Real
# other speakers were not measured: raise these if someone else's voice gets through.
# `hodor enroll` prints the owner's own range to adjust by.
LOW = float(os.environ.get("HODOR_VOICE_LOW", "0.40"))
HIGH = float(os.environ.get("HODOR_VOICE_HIGH", "0.50"))
# The wake word alone is too short to tell voices apart (others reached 0.41, the enrolled
# voice 0.44): it only keeps out a clearly different voice. The turn is what gets checked.
WAKE_LOW = float(os.environ.get("HODOR_WAKE_LOW", "0.25"))
# «Ходор, спи» said to a sleeping Hodor contains the name too; it must not wake him.
SLEEP_WORDS = re.compile(r"(?<!\w)(спи|отбой)(?!\w)")
# Heard while asleep (the announcer may be talking): stop the speech, stay asleep.
# The small model splits «стоп» into «с топ» at times.
STOP_WORDS = re.compile(r"(?<!\w)(стоп|с топ|стой|хватит|тихо|замолчи)(?!\w)")
# Awake, the stop word is caught here as well: a lone «стоп» over Hodor's speech is too short
# for the cloud's turn detection, which sat on it for 8 s. It must be the whole utterance:
# «скажи Зории стоп» is a command for the model, not for Hodor.
AWAKE_STOP = re.compile(r"^(?:[хв][оа]д[оаеё]р )?(?:стоп|с топ|стой|хватит|замолчи)(?: стоп| с топ)*$")
# The wake word in the local transcript. The small model often hears «эй Ходор» as
# «лиходор», «и ходор», «и водар», «ходер»: match the name anywhere, in those spellings.
WAKE = re.compile(r"[хв][оа]д[оаеё]р")
# The model was never taught the name and at times drops it («Эй, Ходор, кто меня ждёт?» came
# out as «кто меня ждёт»). The decoder is biased towards these phrases; 0 turns the bias off.
WAKE_PHRASES = ("ходор", "эй ходор")
WAKE_BIAS = float(os.environ.get("HODOR_WAKE_BIAS", "2.0"))
# The name as cloud recognition may spell it, and the words that only call him.
_NAME = re.compile(r"[хв][оа]д[оаеё]р\w*|h[oa]dd?[oe]r\w*", re.IGNORECASE)
_CALL_WORDS = {"эй", "хей", "hey", "и", "а", "ну", "о"}


def wake_bias(model_dir: Path) -> dict:
    """Recognizer options that bias decoding towards WAKE_PHRASES. Writes the two small files
    sherpa-onnx wants next to the model: the BPE vocabulary as text, and the phrases."""
    if WAKE_BIAS <= 0:
        return {}
    import sentencepiece

    vocab, phrases = model_dir / "bpe.vocab", model_dir / "wake-phrases.txt"
    if not vocab.exists():
        sp = sentencepiece.SentencePieceProcessor(model_file=str(model_dir / "bpe.model"))
        vocab.write_text("".join(f"{sp.id_to_piece(i)}\t{sp.get_score(i)}\n" for i in range(sp.get_piece_size())))
    phrases.write_text("".join(f"{p}\n" for p in WAKE_PHRASES))
    return {"decoding_method": "modified_beam_search", "max_active_paths": 4, "hotwords_file": str(phrases),
            "hotwords_score": WAKE_BIAS, "modeling_unit": "bpe", "bpe_vocab": str(vocab)}


def words_besides_name(text: str) -> list[str]:
    """The words of a phrase that are not Hodor's name or a call to him."""
    rest = _NAME.sub(" ", text.lower())
    return [w for w in re.findall(r"\w+", rest) if w not in _CALL_WORDS]
DEBUG = bool(os.environ.get("HODOR_DEBUG"))
# HODOR_DEBUG_WAV=<path>: also write the raw microphone audio there (debugging only).
DEBUG_WAV = os.environ.get("HODOR_DEBUG_WAV")
MIN_SECONDS = 0.5  # less speech than this cannot be told apart at all


class Voice(Enum):
    OWNER = "owner"      # sure
    UNSURE = "unsure"    # likely the owner: act only with a spoken "да"
    SHORT = "short"      # too little speech to tell ("да", "стоп"): only an answer to a question
    OTHER = "other"      # someone else: ignore


def verdict(score: float | None) -> Voice:
    if score is None:
        return Voice.SHORT
    if score < LOW:
        return Voice.OTHER
    return Voice.OWNER if score >= HIGH else Voice.UNSURE


def floats(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def speech_only(audio: np.ndarray, frame: int = 320) -> np.ndarray:
    """Drops the quiet 20 ms frames: silence in the window only blurs the voiceprint."""
    n = len(audio) // frame
    if n == 0:
        return audio
    frames = audio[: n * frame].reshape(n, frame)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    keep = rms > max(0.005, 0.1 * float(np.percentile(rms, 95)))
    return frames[keep].reshape(-1)


class Voiceprint:
    def __init__(self):
        import sherpa_onnx

        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODELS / "wespeaker_en_voxceleb_CAM++.onnx"))
        self.extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)

    def embed(self, audio: np.ndarray) -> np.ndarray | None:
        audio = speech_only(audio)
        if len(audio) < MIN_SECONDS * SAMPLE_RATE:
            return None
        stream = self.extractor.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio)
        stream.input_finished()
        e = np.array(self.extractor.compute(stream), dtype=np.float32)
        return e / (np.linalg.norm(e) or 1.0)

    @staticmethod
    def similarity(a: np.ndarray, profile: np.ndarray) -> float:
        """profile: one embedding per enrollment phrase (rows); compared with their mean."""
        mean = np.atleast_2d(profile).mean(axis=0)
        return float(a @ (mean / (np.linalg.norm(mean) or 1.0)))


class Ear:
    """Wake word + voiceprint over 16 kHz mono PCM. Feed it every input chunk."""

    def __init__(self):
        import sherpa_onnx

        if not PROFILE.exists():
            raise FileNotFoundError(f"no voiceprint at {PROFILE}: run `hodor enroll` first")
        self.profile = np.load(PROFILE)
        self.voice = Voiceprint()
        d = MODELS / "asr-ru"
        self.asr = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(d / "tokens.txt"), encoder=str(d / "encoder.int8.onnx"),
            decoder=str(d / "decoder.onnx"), joiner=str(d / "joiner.int8.onnx"),
            num_threads=1, sample_rate=SAMPLE_RATE, feature_dim=80,
            enable_endpoint_detection=True, rule1_min_trailing_silence=1.2,
            rule2_min_trailing_silence=0.6, rule3_min_utterance_length=10.0,
            **wake_bias(d),
        )
        self.stream = self.asr.create_stream()
        # the last ~12 s of audio, for scoring the wake phrase and each turn
        self._recent: deque[tuple[float, np.ndarray]] = deque()
        self._keep = 12.0
        self.awake_until = 0.0
        self.last_wake_score: float | None = None
        self._utt_t0: float | None = None  # when the utterance being decoded began
        self.wake_heard = ""               # the local transcript at the last wake
        self.wake_from = 0.0               # when that utterance began

    @property
    def awake(self) -> bool:
        return time.monotonic() < self.awake_until

    def keep_awake(self, extra: float = 0.0) -> None:
        """Stay awake AWAKE_SECONDS from now, plus `extra` (Hodor's speech still queued).
        Never shortens a longer awake time already set."""
        self.awake_until = max(self.awake_until, time.monotonic() + extra + AWAKE_SECONDS)

    def sleep(self) -> None:
        self.awake_until = 0.0

    def feed(self, chunk: bytes) -> str | None:
        """Takes a chunk. "wake" when «Эй, Ходор» was just said in the owner's voice, "stop" when
        a stop word was said (asleep: anywhere in a phrase; awake: alone), else None."""
        now = time.monotonic()
        audio = floats(chunk)
        self._recent.append((now, audio))
        while self._recent and now - self._recent[0][0] > self._keep:
            self._recent.popleft()
        awake = self.awake
        if self._utt_t0 is None:
            self._utt_t0 = now
        self.stream.accept_waveform(SAMPLE_RATE, audio)
        while self.asr.is_ready(self.stream):
            self.asr.decode_stream(self.stream)
        heard = self.asr.get_result(self.stream)
        if awake:
            stop = bool(AWAKE_STOP.match(heard.strip()))
            if stop or self.asr.is_endpoint(self.stream):
                self.asr.reset(self.stream)
                self._utt_t0 = None
            return "stop" if stop else None
        woke = bool(WAKE.search(heard)) and not SLEEP_WORDS.search(heard)
        if DEBUG:
            self._debug(audio, heard)
        stop = not woke and bool(STOP_WORDS.search(heard))
        if woke or stop or self.asr.is_endpoint(self.stream):
            self.asr.reset(self.stream)  # a new utterance; nothing is kept
            self.wake_heard, self.wake_from = heard, self._utt_t0 or now
            self._utt_t0 = None
        if stop:
            return "stop"
        if not woke:
            return None
        self.last_wake_score = self.score(since=now - 3.0)
        if self.last_wake_score is not None and self.last_wake_score < WAKE_LOW:
            if DEBUG:
                print(f"[wake word, but not the owner's voice: {self.last_wake_score:.2f}]", flush=True)
            return None
        self.keep_awake()
        return "wake"

    def replay(self, limit: float = 8.0) -> list[bytes]:
        """The audio of the utterance that woke Hodor, up to but not including the newest
        chunk: said before the door opened, so recognition never got it. With it, «Ходор,
        какие сессии?» and «прочитай ответ, Ходор» arrive whole."""
        since = max(self.wake_from, time.monotonic() - limit)
        chunks = [a for t, a in list(self._recent)[:-1] if t >= since]
        return [(a * 32768).clip(-32768, 32767).astype("<i2").tobytes() for a in chunks]

    def peak_since(self, since: float) -> float:
        """The loudest sample heard since `since` (0..1)."""
        return max((float(np.abs(a).max(initial=0)) for t, a in self._recent if t >= since), default=0.0)

    def _debug(self, audio: np.ndarray, heard: str) -> None:
        if DEBUG_WAV:
            if not hasattr(self, "_wav"):
                import wave

                self._wav = wave.open(DEBUG_WAV, "wb")
                self._wav.setnchannels(1)
                self._wav.setsampwidth(2)
                self._wav.setframerate(SAMPLE_RATE)
            self._wav.writeframes((audio * 32768).astype("<i2").tobytes())
        self._dbg_n = getattr(self, "_dbg_n", 0) + len(audio)
        self._dbg_peak = max(getattr(self, "_dbg_peak", 0.0), float(np.abs(audio).max(initial=0)))
        if heard and heard != getattr(self, "_dbg_heard", ""):
            print(f"[heard] {heard}", flush=True)
        self._dbg_heard = heard
        if self._dbg_n >= SAMPLE_RATE * 3:
            print(f"[mic] {time.strftime('%H:%M:%S')} {self._dbg_n / SAMPLE_RATE:.1f}s, peak {self._dbg_peak:.3f}", flush=True)
            self._dbg_n, self._dbg_peak = 0, 0.0

    def score(self, since: float) -> float | None:
        """Similarity to the owner's voiceprint of the audio heard since `since` (monotonic s)."""
        chunks = [a for t, a in self._recent if t >= since]
        if not chunks:
            return None
        e = self.voice.embed(np.concatenate(chunks))
        return None if e is None else self.voice.similarity(e, self.profile)

    def close(self) -> None:
        if hasattr(self, "_wav"):
            self._wav.close()


PROMPTS = [
    "Эй, Ходор!",
    "Эй, Ходор.",
    "Ходор, ты тут?",
    "Эй, Ходор!",
    "Эй, Ходор, что сейчас делают все сессии?",
    "Скажи Зории, чтобы продолжала, и покажи мне Teachcraft.",
    "Привет, Ходор. Я сегодня работаю над голосовым помощником, он слушает только мой голос.",
    "Отправь в Polaris: запусти тесты и напиши, что упало.",
    "Ходор, кто ждёт моего ответа? Прочитай коротко, без подробностей.",
    "Один, два, три, четыре, пять, шесть, семь, восемь, девять, десять.",
]


def enroll() -> None:
    """Record the owner's voiceprint from the microphone and save it to PROFILE (mode 600)."""
    import pyaudio

    from .voice import _device

    # The voiceprint belongs to a microphone as much as to a voice: enrolled on the laptop
    # microphone, the owner scored 0.26-0.66 through headphones. Enroll on the one Hodor uses.
    idx, name = _device("in", os.environ.get("HODOR_IN"))
    voice = Voiceprint()
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=SAMPLE_RATE, input=True, frames_per_buffer=1600,
                     input_device_index=idx)
    embeddings = []
    print(f"Микрофон: {name}.")
    print(f"Скажи вслух {len(PROMPTS)} фраз обычным голосом, в тишине.")
    try:
        for i, text in enumerate(PROMPTS, 1):
            seconds = 3 if len(text) < 20 else 5
            input(f"\n[{i}/{len(PROMPTS)}] Enter — и скажи: «{text}» ({seconds} с) ")
            stream.read(stream.get_read_available(), exception_on_overflow=False)  # drop old audio
            data = b"".join(stream.read(1600, exception_on_overflow=False) for _ in range(seconds * 10))
            e = voice.embed(floats(data))
            if e is None:
                print("  не расслышал, пропускаю")
                continue
            embeddings.append(e)
            print("  записал")
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()
    if len(embeddings) < 3:
        raise SystemExit("Мало записей, попробуй ещё раз.")
    profile = np.stack(embeddings)
    # How each phrase scores against the rest: the owner's own range, to set LOW/HIGH by.
    own = [Voiceprint.similarity(e, np.delete(profile, i, axis=0)) for i, e in enumerate(embeddings)]
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    if PROFILE.exists():
        PROFILE.replace(PROFILE.with_name("voice.previous.npy"))  # one step back, in case
    np.save(PROFILE, profile)
    PROFILE.chmod(0o600)
    print(f"\nГолос сохранён: {PROFILE}")
    print(f"Твои фразы против остальных: от {min(own):.2f} до {max(own):.2f} "
          f"(сейчас «точно ты» от {HIGH}, «не ты» ниже {LOW}).")
