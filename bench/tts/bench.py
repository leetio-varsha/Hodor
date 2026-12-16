"""Local Russian speech engines on Hodor's kind of phrases: load time, time to synthesize,
speed against real time, and WAV samples to judge by ear.

    uv run --group local-tts python bench/tts/bench.py [engine ...]
    RAW=1 …    give the engines the text as it is, without hodor.speakable

Models: scripts/fetch-models.sh. The espeech engine also needs f5-tts, ruaccent and its
checkpoint in HODOR_TTS_DIR/espeech (not fetched by the script: it lost, see README.md)."""
import json
import os
import statistics
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

from hodor.local_tts import TTS_DIR as MODELS
from hodor.speakable import speakable

HERE = Path(__file__).parent
RAW = bool(os.environ.get("RAW"))
OUT = HERE / ("samples-raw" if RAW else "samples")
PHRASES = [
    "Да?",
    "Отправил в Зорию.",
    "Zoria ждёт тебя: она заблокирована на эпике монетизации.",
    "Сейчас работают две сессии: Polaris, мастер-сессия по плану дня, и Teachcraft, хвосты ревью дизайн-системы.",
    "Это рискованно. Отправить в Home: «смерджи пулл-реквест»? Скажи «подтверждаю», чтобы отправить.",
    "Израсходовано 14 445 символов из 40 000, до обновления 29 дней.",
    "Все тесты прошли, замок с ветки снят, и я всё ещё жду ответа по плану.",
    "Сессия закончила: она исправила три теста и открыла пулл-реквест номер двадцать восемь.",
    "Я диспетчер: вижу список твоих сессий, могу прочитать, что они ответили, и передать им твою просьбу.",
    "Отправляю в Teachcraft: «прогони тесты и напиши, что упало». Скажи «стоп», чтобы отменить.",
    "Не получилось прочитать мастер-сессию: по адресу она сейчас не находится, хотя в списке она есть.",
    "Нет, напрямую ноутбуком я не управляю. Я работаю только с сессиями агентов в Herdr.",
    "Зория спрашивает, удалять ли старые миграции. Она ждёт твоего ответа уже семь минут.",
    "Последнее, что я отправил, это просьба вывести список файлов. Она ждёт подтверждения.",
    "Сессия про Романа подготовила черновик ответа в две строки и просит его проверить.",
    "Ладно, не отправляю.",
    "Я снова на связи.",
    "Для этого нужно сказать «подтверждаю». Или «нет», чтобы отменить.",
    "В Argus закончилась задача по новым тестам, все проверки зелёные.",
    "Израсходовано три четверти месячного лимита озвучки, до обновления одиннадцать дней.",
]
TEXTS = PHRASES if RAW else [speakable(p) for p in PHRASES]


def save(path, pcm: np.ndarray, rate: int):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.astype("<i2").tobytes())


def piper(voice):
    from piper import PiperVoice
    v = PiperVoice.load(str(MODELS / "piper" / f"ru_RU-{voice}-medium.onnx"))
    rate = v.config.sample_rate

    def synth(text):
        first, parts, t0 = None, [], time.perf_counter()
        for c in v.synthesize(text):
            first = first or time.perf_counter() - t0
            parts.append(np.frombuffer(c.audio_int16_bytes, dtype="<i2"))
        return np.concatenate(parts), rate, first
    return synth


def silero(speaker):
    import torch
    torch.set_num_threads(4)
    m = torch.package.PackageImporter(str(MODELS / "silero" / "v5_ru.pt")).load_pickle("tts_models", "model")
    m.to(torch.device("cpu"))

    def synth(text):
        a = m.apply_tts(text=text, speaker=speaker, sample_rate=48000)
        return (a.numpy() * 32767).clip(-32768, 32767), 48000, None
    return synth


def say(voice):
    def synth(text):
        tmp = OUT / "_say.wav"
        subprocess.run(["say", "-v", voice, "--data-format=LEI16@22050", "-o", str(tmp), text], check=True)
        with wave.open(str(tmp)) as w:
            return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2"), 22050, None
    return synth


_F5 = {}


def espeech(nfe, ref="silero-eugene"):
    """ESpeech-TTS-1 RL-V2 (F5-TTS, Russian). It clones a reference voice: a Silero sample here."""
    from f5_tts.infer.utils_infer import infer_process, load_model, load_vocoder, preprocess_ref_audio_text
    from f5_tts.model import DiT
    from ruaccent import RUAccent
    if not _F5:
        cfg = dict(dim=1024, depth=22, heads=16, ff_mult=2, text_dim=512, conv_layers=4)
        _F5["model"] = load_model(DiT, cfg, str(MODELS / "espeech/espeech_tts_rlv2.pt"), vocab_file=str(MODELS / "espeech/vocab.txt"))
        _F5["vocoder"] = load_vocoder()
        _F5["accent"] = RUAccent(); _F5["accent"].load(omograph_model_size="turbo3.1", use_dictionary=True, tiny_mode=False)
    ref_text = "Зория спрашивает, удалять ли старые миграции. Она ждёт твоего ответа уже семь минут."
    ref_audio, ref_text = preprocess_ref_audio_text(str(HERE / f"samples/13-{ref}.wav"), _F5["accent"].process_all(ref_text), show_info=lambda *a: None)

    def synth(text):
        wav, rate, _ = infer_process(ref_audio, ref_text, _F5["accent"].process_all(text), _F5["model"], _F5["vocoder"],
                                     nfe_step=nfe, show_info=lambda *a: None)
        return (np.asarray(wav) * 32767).clip(-32768, 32767), rate, None
    return synth


ENGINES = {
    **{f"espeech-nfe{n}": (lambda n=n: espeech(n)) for n in (32, 16, 8)},
    "say-milena": lambda: say("Milena"),
    **{f"piper-{v}": (lambda v=v: piper(v)) for v in ("dmitri", "denis", "ruslan", "irina")},
    **{f"silero-{s}": (lambda s=s: silero(s)) for s in ("eugene", "aidar", "baya", "xenia", "kseniya")},
}

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    rows = []
    for name in sys.argv[1:] or ENGINES:
        t0 = time.perf_counter()
        try:
            synth = ENGINES[name]()
            synth("Проверка.")  # warm up
        except Exception as e:
            print(f"{name}: FAILED to load: {e!r}"); continue
        load = time.perf_counter() - t0
        times, rtfs, firsts, failed = [], [], [], []
        for i, p in enumerate(TEXTS):
            try:
                ts = []
                for _ in range(3):
                    a = time.perf_counter(); pcm, rate, first = synth(p); ts.append(time.perf_counter() - a)
                dur = len(pcm) / rate
                times.append(statistics.median(ts)); rtfs.append(statistics.median(ts) / dur)
                if first: firsts.append(first)
                save(OUT / f"{i + 1}-{name}.wav", pcm, rate)
            except Exception as e:
                failed.append((i + 1, repr(e)[:90]))
        row = dict(engine=name, load_s=round(load, 2), short_s=round(times[0], 3) if times else None,
                   median_s=round(statistics.median(times), 3) if times else None,
                   long_s=round(max(times), 3) if times else None,
                   rtf=round(statistics.median(rtfs), 3) if rtfs else None,
                   first_chunk_s=round(statistics.median(firsts), 3) if firsts else None, failed=failed)
        rows.append(row); print(json.dumps(row, ensure_ascii=False), flush=True)
    (HERE / ("results-raw.json" if RAW else "results.json")).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
