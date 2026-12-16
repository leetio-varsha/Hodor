"""Round trip: every sample is transcribed by Whisper (large-v3-turbo, local) and compared with
the text it was made from. Shows words an engine drops or garbles; says nothing about how
natural the voice is.

    uv run --group local-tts --with faster-whisper python bench/tts/score.py [engine ...]
"""
import json
import re
import sys
import wave
from pathlib import Path

import numpy as np
from bench import OUT, PHRASES
from faster_whisper import WhisperModel
from scipy.signal import resample_poly

from hodor.speakable import speakable

# One word or two, the same to the ear.
SAME = (("пул реквест", "пулл реквест"), ("пулреквест", "пулл реквест"), ("пул-реквест", "пулл-реквест"),
        ("пола рис", "поларис"), ("тич крафт", "тичкрафт"), ("мастер сессия", "мастер-сессия"))


def load(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("float32") / 32768
        rate = w.getframerate()
    return a if rate == 16000 else resample_poly(a, 16000, rate).astype("float32")


def norm(t: str) -> list[str]:
    t = speakable(t)
    for a, b in SAME:
        t = re.sub(a, b, t, flags=re.I)
    return re.sub(r"[^\w\s]", " ", t.lower().replace("ё", "е")).split()


def wer(ref: list[str], hyp: list[str]) -> int:
    d = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, h in enumerate(hyp, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (r != h))
    return d[-1]


if __name__ == "__main__":
    model = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8", cpu_threads=8)
    want, out = sys.argv[1:], {}
    for f in sorted(OUT.glob("[0-9]*-*.wav")):
        i, engine = f.stem.split("-", 1)
        if want and not any(engine.startswith(w) for w in want):
            continue
        segments, _ = model.transcribe(load(f), language="ru", beam_size=5, condition_on_previous_text=False)
        heard = " ".join(s.text.strip() for s in segments)
        ref = norm(PHRASES[int(i) - 1])
        e = out.setdefault(engine, {"errors": 0, "words": 0, "heard": {}})
        e["errors"] += wer(ref, norm(heard))
        e["words"] += len(ref)
        e["heard"][i] = heard
    for engine, e in out.items():
        print(f"{engine:16s} {100 * e['errors'] / e['words']:5.1f}% of words lost or changed")
    (OUT.parent / "scores.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
