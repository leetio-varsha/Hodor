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

Making the text readable first is worth more than the choice of engine. Words lost, the same
phrases given as they are and through `speakable`:

| | As it is | Through `speakable` |
|---|---|---|
| Silero, five voices | 13 to 20% | 2 to 7% |
| Piper, four voices | 16 to 30% | 7 to 11% |
| macOS Milena | 18% | 7% |

What the numbers led to:

- **Prepare the text.** Silero drops Latin words and digits without a
  sound: "Zoria ждёт тебя" came out as "ждёт тебя". Piper garbles Latin names. Milena reads
  « aloud as "backslash". Hence `speakable`: names to Cyrillic, numbers to words, no quotes.
- Silero and Piper are fast enough for a conversation and are wired in (`HODOR_TTS`).
- ESpeech clones a voice and loses few words, but a second or more per phrase is too slow
  for speech that has to start at once. Not wired in.
- Milena was rejected by ear. How natural a voice is, no row of this table says.

## Listen and check

- [`listen.html`](listen.html): 11 voices by 7 phrases with players; open it from a clone.
- [`samples-2026-12-11/`](samples-2026-12-11): the same clips as MP3.
- [`results-2026-12-11.json`](results-2026-12-11.json): the table above.
- [`raw/`](raw): every timing, and what Whisper heard for each phrase, before
  (`*-plain.json`) and after (`*-speakable.json`) the text was prepared.

Left out: the audio of Milena and Irina, whose terms do not clearly allow it, and the
transcripts of two phrases that named private projects (they still count in the totals). The
scripts have been tidied since and those two phrases reworded; the method is the same. The
samples keep their voices' licenses, not this repository's: Silero, and ESpeech cloned from
it, CC BY-NC-SA 4.0; Piper Ruslan CC BY-NC-SA 4.0; Piper Dmitri and Denis come from CC0 data.

## Run it again

```sh
scripts/fetch-models.sh silero && scripts/fetch-models.sh piper
uv run --group local-tts python bench/tts/bench.py silero-eugene piper-dmitri
uv run --group local-tts --with faster-whisper python bench/tts/score.py
```
