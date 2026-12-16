<p align="center"><img src="docs/assets/banner.svg" alt="Hodor: talk to your coding agents. Nothing risky gets past him without your word." width="100%"></p>

<p align="center">
  <a href="https://github.com/leetio-varsha/Hodor/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/leetio-varsha/Hodor/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB">
  <img alt="macOS" src="https://img.shields.io/badge/macOS-Apple%20Silicon-555">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-green"></a>
</p>

Hodor is a hands-free voice assistant for coding agents. Several Claude Code sessions run
side by side in [Herdr](https://herdr.dev); you say "Hey Hodor", ask who is waiting for you, dictate the next instruction to one of them, and hear its answer. When an
agent finishes or gets stuck, Hodor speaks first.

Those agents run with their permission prompts switched off, so a misheard sentence could
merge, deploy or delete something. Most of the work here went into making that safe, and
into making the conversation quick enough to feel like one.

> **Status: working, parked.** Built and used on real sessions in December 2026; its author
> has since moved to Claude Duet for everyday voice control. What works, what was never
> tested and how to pick it up again: [docs/STATUS.md](docs/STATUS.md).

## What it sounds like

Hodor speaks and understands Russian; code and docs are in English.

| | Said aloud | Meaning |
|---|---|---|
| You | Эй, Ходор, кто меня ждёт? | Hey Hodor, who is waiting for me? |
| Hodor | Zoria ждёт тебя. Остальные работают. | Zoria is waiting for you. The rest are working. |
| You | Скажи ей: прогони тесты и напиши, что упало. | Tell her: run the tests and write what failed. |
| Hodor | Отправляю в Zoria: «прогони тесты и напиши, что упало». Скажи «стоп», чтобы отменить. | Reads it back; it goes out after 3 seconds unless you say stop. |
| Hodor | Zoria: упал один тест, в авторизации. | The agent has finished; Hodor tells its reply unasked. |
| You | Скажи ей: смержи пулл-реквест. | Tell her: merge the pull request. |
| Hodor | Это рискованно… Скажи «подтверждаю», чтобы отправить. | Risky: waits for the code word. A plain "yes" does nothing. |

## How it works

```mermaid
flowchart LR
  mic([Microphone]) --> ear
  subgraph mac [On this Mac]
    ear["Wake word + voiceprint<br/>sherpa-onnx"] --> turn["Turn detection<br/>Silero VAD, Smart Turn v3"]
    focus["Focus<br/>which session is meant"]
    gate{"Confirmation gate<br/>plain code"}
    herdr["Herdr CLI"]
  end
  turn --> stt["Speech to text<br/>Scribe v2 Realtime"] --> focus --> llm["Claude Haiku<br/>six tools"]
  llm -- "wants to send" --> gate
  gate -- "stop / yes / code word" --> herdr --> agents([Agent sessions])
  agents -- "done, waiting, error" --> say
  llm -- "answers" --> say["Text to speech<br/>ElevenLabs, or local Silero / Piper"] --> phones([Headphones])
```

Asleep, no audio leaves the machine. The pipeline is [Pipecat](https://github.com/pipecat-ai/pipecat);
the brain is the Claude Agent SDK on a Claude subscription, or the Claude API.

## The interesting parts

**The gate is code, not a prompt.** The model can only *queue* a message to a session. Code
decides how much confirmation it needs, reads it back, and parses your answer itself. The
model may ask for a stricter level, never a looser one. [`gate.py`](src/hodor/gate.py)

| Level | When | What it takes |
|---|---|---|
| Run | status, summaries, switching tabs | nothing |
| Window | an ordinary instruction to the session you are talking with | 3 seconds without "stop" |
| Ask | another session, an agent's question, a paraphrase, an unsure voice | "yes" |
| Code word | merge, push, deploy, delete, secrets, messages to people, paying | "подтверждаю" (I confirm) |

**It answers one voice.** A local speaker embedding scores every turn against an enrolled
voiceprint. A clear stranger is ignored; a voice that is only *probably* the owner's makes
every send wait for a "yes". On the owner's recordings 91% of turns were "sure"; 21 synthetic voices
never scored above 0.27 against a threshold of 0.40. [`listen.py`](src/hodor/listen.py)

**"Tell her" has to mean someone.** Code keeps one session in focus, from your words, from
your reaction to an announcement, or from your "yes". The model cannot move it, so a wrong
guess ends in a question and not in the wrong terminal. [`focus.py`](src/hodor/focus.py)

**Latency was mostly one mistake.** A send took 3 to 7 seconds because the SDK loaded every
connector of the account into each call: 405 tools, about 325,000 tokens. With only
Hodor's own six it is about 5,000, and a send in mid-dialogue takes 2.0 s from the end of
your phrase to the first sound.

**Interrupting feels human.** Start talking and Hodor fades out; if it was only a cough he
picks up where he was. He knows a pause from the end of a sentence, and talk in the room
from talk to him. [`fade.py`](src/hodor/fade.py)

**Rehearsals instead of talking to yourself.** Recorded phrases are played through the real
pipeline as if they were the microphone, dry or against throwaway sessions, and a script
prints the timeline. Most fixes were found and checked this way. [`rehearsal.py`](src/hodor/rehearsal.py)

**Local voices, measured.** Four engines in 13 configurations, timed and sent back through
Whisper to count lost words. One engine silently skipped every Latin name and number.
[`bench/tts`](bench/tts)

## Try it

You need an Apple Silicon Mac, [uv](https://docs.astral.sh/uv/), Herdr running with a few
sessions, and Claude Code logged in. Voice also needs PortAudio (`brew install portaudio`),
headphones and an [ElevenLabs](https://elevenlabs.io) key.

```sh
git clone https://github.com/leetio-varsha/Hodor && cd Hodor
uv sync
uv run hodor sessions            # what every session is doing
uv run hodor chat                # the whole assistant, typed instead of spoken

scripts/fetch-models.sh          # wake word and voiceprint models, 55 MB
export ELEVENLABS_API_KEY=…      # or keep it in Bitwarden, see docs/USAGE.md
uv run hodor enroll              # record your voiceprint, once
uv run hodor voice               # sleeps until "Эй, Ходор"
```

`uv run pytest` runs the tests: no microphone, network or keys needed. Settings, rehearsals,
local voices and the on/off switch are in [docs/USAGE.md](docs/USAGE.md).

## Where things are

```
src/hodor/    gate.py  focus.py  core.py        the decisions: confirmation, target, the model
              voice.py  listen.py  fade.py      the Pipecat pipeline, the ear, interruptions
              herdr.py  announcer.py            sessions: read, send, and what changed
              local_tts.py  speakable.py        voices made on this Mac
              rehearsal.py                      recorded phrases as the microphone
tests/        the rules above, as tests
bench/tts/    the comparison of local voices
docs/         USAGE  ·  DESIGN (decisions and what came of them)  ·  STATUS
```

## Limits

- Russian only: the wake word, the prompt and the gate's word lists are Russian (the risky
  words are also matched in English).
- A voiceprint decides whom to listen to, not what is allowed. A recording can pass it,
  which is why the code word exists.
- Built for Herdr's command line. Another terminal manager means rewriting `herdr.py`.

## License

MIT, see [LICENSE](LICENSE). The models are downloaded separately under their own licenses;
the Silero voices are CC BY-NC (no commercial use), and `piper-tts`, an optional
dependency, is GPL-3.0.
