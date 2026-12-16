# Which local voice speaks Russian well enough?

Hodor's default voice is a paid service with a monthly allowance. This bench looks for one
that runs on the Mac: how long a phrase takes, and how many of its words survive.

Measured 2026-12-11 on an M4 Max, 20 phrases of the kind Hodor says (216 words), after
`hodor.speakable` made the text readable for these engines. "Words lost" is a round trip:
the speech is transcribed by a local Whisper large-v3-turbo and compared with the text. Part
of it is Whisper's own misses on invented project names, so compare rows, not absolutes.

| Engine, voice | A phrase (median) | Longest | Words lost |
|---|---|---|---|
| Silero v5, Eugene | 0.03 s | 0.04 s | 6.5% |
| Silero v5, Xenia | 0.03 s | 0.04 s | 3.7% |
| Silero v5, Kseniya | 0.03 s | 0.05 s | 5.1% |
| Silero v5, Aidar | 0.03 s | 0.05 s | 2.3% |
| Silero v5, Baya | 0.03 s | 0.05 s | 7.4% |
| Piper, Ruslan | 0.06 s | 0.07 s | 9.3% |
| Piper, Dmitri | 0.06 s | 0.08 s | 10.2% |
| Piper, Denis | 0.06 s | 0.08 s | 10.6% |
| Piper, Irina | 0.07 s | 0.10 s | 7.4% |
| macOS `say`, Milena | 0.70 s | 0.72 s | 6.9% |
| ESpeech (F5-TTS), 8 steps | 1.02 s | 1.24 s | 5.1% |
| ESpeech (F5-TTS), 16 steps | 1.98 s | 2.58 s | 4.2% |
| ESpeech (F5-TTS), 32 steps | 3.62 s | 4.51 s | 5.1% |

What the numbers led to:

- **The text matters more than the engine.** Silero drops Latin words and digits without a
  sound: "Zoria ждёт тебя" came out as "ждёт тебя". Piper garbles Latin names. Milena reads
  « aloud as "backslash". Hence `speakable`: names to Cyrillic, numbers to words, no quotes.
- Silero and Piper are fast enough for a conversation and are wired in (`HODOR_TTS`).
- ESpeech clones a voice and loses few words, but a second or more per phrase is too slow
  for speech that has to start at once. Not wired in.
- Milena was rejected by ear. How natural a voice is, no row of this table says.

Raw figures: [`results-2026-12-11.json`](results-2026-12-11.json). The scripts have been
tidied since, and two phrases reworded; the engines and the method are the same.

```sh
scripts/fetch-models.sh silero && scripts/fetch-models.sh piper
uv run --group local-tts python bench/tts/bench.py silero-eugene piper-dmitri
uv run --group local-tts --with faster-whisper python bench/tts/score.py
```
