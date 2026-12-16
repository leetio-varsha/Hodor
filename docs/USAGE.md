# Using Hodor

## Commands

| `uv run hodor …` | |
|---|---|
| `chat` | the assistant in a text console; announcements appear as they happen |
| `sessions` | what every session is doing |
| `watch` | only the announcements |
| `enroll` | record your voiceprint, once, through the microphone you will use |
| `voice` | by voice: sleeps until «Эй, Ходор», answers only your voice |
| `voice --open` | no wake word and no voiceprint; a quiet room only |
| `voices` | audition ElevenLabs voices (`--ru`, `--all`, or names) |
| `credits` | how much of the month's speech allowance is spent |
| `record`, `replay` | rehearsals, see below |

## Keys and models

`src/hodor/secrets.py` takes `ELEVENLABS_API_KEY` from the environment or, when unset, from
the Bitwarden item `ElevenLabs API — hodor` (the vault must be unlocked: `bw unlock --raw >
~/.bw_session`, mode 600). Keys never go into the repo.

`HODOR_BACKEND=subscription` (the default) runs Claude through the Agent SDK on the Claude
plan of the logged-in Claude Code. `HODOR_BACKEND=api` calls the Claude API
(`src/hodor/api_brain.py`), billed per token, with the credentials of `ant auth login`.
`ANTHROPIC_API_KEY` is ignored on purpose, so the subscription is never billed as API use by
accident.

Whole turns without audio, 24 phrases on a fake fleet, 2026-12-11:

| Backend | Median | p90 | |
|---|---|---|---|
| subscription | 1.7 s | 2.7 s | |
| API, adaptive thinking | 1.2 s | 2.2 s | the default for `api` |
| API, thinking off | 0.9 s | 1.8 s | reasons inside the reply, which is then spoken |

## Settings

KEY=VALUE lines in `~/.config/hodor/env` are read by `bin/hodor-switch`; a run by hand takes
them from the environment.

| | |
|---|---|
| `HODOR_IN`, `HODOR_OUT` | a part of the microphone's and the speaker's name, e.g. `AirPods` |
| `HODOR_VOICE` | an ElevenLabs voice id |
| `HODOR_TTS`, `HODOR_LOCAL_VOICE` | a local voice, see below |
| `HODOR_MODEL`, `HODOR_EFFORT` | default `haiku`, `low` |
| `HODOR_BACKEND` | `subscription` or `api` |
| `HODOR_AGENT_CMD` | what a new agent session runs, default `claude` |
| `HODOR_AWAKE` | seconds awake after the last exchange, default 40 |
| `HODOR_VOICE_LOW`, `HODOR_VOICE_HIGH` | voiceprint thresholds, default 0.40 and 0.50; `enroll` prints your own range |
| `HODOR_VOICE_NOTE=0` | no "I am on a voice link" note in the first message to an agent |
| `HODOR_IGNORE` | sessions Hodor leaves alone, by address |
| `HODOR_DEBUG=1` | the full log |

## On and off

    bin/hodor-switch on | off | toggle | status

runs `hodor voice` as a background Herdr terminal named `hodor-voice` (`hc read hodor-voice`
shows what it heard and said) and prints `on`, `off` or `failed: <why>`. Symlink it into
`PATH` and bind it to a key in Herdr.

When the headphones go away the streams to them are dead: Hodor goes quiet, labels his
terminal `hodor=waiting`, and starts again when they are back («Я снова на связи»), with the
focus he had. What sessions did meanwhile is not told afterwards: ask.

## Names and the focus

A space may hold several sessions, so each has a spoken name: the space alone when it holds
one agent (`Zoria`), else the space and the tab when the tab is a word (`Home, test`), else
the space and the start of the title (`Polaris, Сообщение от романа`).

The focus is the one session of the conversation. Code sets it, never the model:

- your words name exactly one session, or
- you speak within 20 s of a session's announcement without naming another, or
- you say «да» to a read-back (it names the session in full).

While it holds, «скажи ей…», «прочитай», «что она ответила» go to that session. A send to it
goes out after the 3 s window; a send anywhere else waits for «да». When that session
answers, Hodor tells the reply without being asked (as it is up to 500 characters, retold
when longer) and listens for 40 s without the wake word. The focus is dropped after 3
minutes without a word about it; a session that was sent something keeps it until it
answers, 30 minutes at most.

The first message of a conversation ends with a note that you are on a voice link: do the
work in full, answer briefly, in plain text. The read-back leaves it out.

## A local voice

Speech from ElevenLabs is paid and has a monthly allowance: Hodor warns at 75, 90 and 97
percent. `HODOR_TTS` puts a voice made on this machine in its place. Recognition still goes
through ElevenLabs.

| `HODOR_TTS` | `HODOR_LOCAL_VOICE` | A phrase takes | |
|---|---|---|---|
| `silero` | `eugene` (default), `aidar`, `baya`, `xenia`, `kseniya` | 0.03 s | CC BY-NC-SA 4.0 |
| `piper` | `dmitri` (default), `denis`, `ruslan`, `irina` | 0.06 s | slips on some words |
| `say` | `HODOR_SAY_VOICE`, default `Milena` | 0.7 s | the macOS voice; nothing to install |

    uv sync --group local-tts
    scripts/fetch-models.sh silero        # or: piper dmitri
    HODOR_TTS=silero uv run --group local-tts hodor voice

Silero and Piper read only Russian letters, so their text goes through `speakable.py`. A
name it spells badly gets a line in `SPOKEN`. Measurements: [bench/tts](../bench/tts).

## Rehearsals

    hodor record              record the test phrases (`hodor record w-`: one set of them)
    hodor replay wake status  a dry run on recordings: the real pipeline, nothing is sent
    hodor replay --live --only t6d,t6g a.wav b.wav@40
                              really sends and hears the answers, but sees and touches only
                              the sessions named: a sandbox of throwaway sessions

`name@4` plays a phrase 4 s after the previous one. Recordings are your voice: they stay in
`~/.config/hodor/samples`. With `HODOR_DEBUG=1` and the output kept in a file,
`scripts/rehearsal_summary.py run.log -b` prints one timeline and how long each answer took.
`HODOR_DEVICE_LIST=<file>`, a device name per line, stands in for the real list to rehearse
headphones going away.

## During calls

Tiho, the author's call assistant, records calls, and Hodor's voice must not land in them.
While Tiho reports a call in `~/Library/Application Support/Tiho/call-state.json`, Hodor says
nothing and hears nothing, and afterwards tells what was held: «Пока ты был на звонке: …».
Any other program can write that file (`HODOR_CALL_STATE` names another path; the writer's
process name must end in `Tiho`, see `callstate.py`). Without the file nothing changes.
