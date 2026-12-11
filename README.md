# Hodor

A hands-free voice assistant for the agent sessions running in [Herdr](https://herdr.dev).
Say "Hey Hodor", ask what the sessions are doing, tell one of them what to do next, and
hear the answer. Hodor also speaks up on its own when an agent finishes or waits for you.

Status: the core works in a text console and by voice (front end B: wake word and voiceprint on the Mac). Design: [docs/DESIGN.md](docs/DESIGN.md).

## Try it (text, no voice yet)

```sh
uv sync
uv run hodor sessions   # what every session is doing
uv run hodor chat       # talk by typing; announcements appear as they happen
uv run hodor watch      # only the announcements
uv run hodor enroll     # once: record your voiceprint
uv run hodor voice      # by voice: sleeps until «Эй, Ходор», answers only your voice
uv run pytest           # the confirmation gate's rules
```

Needs Herdr running and a logged-in Claude Code (the Agent SDK uses the Claude
subscription). `ANTHROPIC_API_KEY` must be unset. `HODOR_MODEL` (default `haiku`) and
`HODOR_EFFORT` (default `low`) pick the model.

## What it does

- **Listens without hands.** A local wake word ("Hey Hodor") opens a conversation; it
  closes after a stretch of silence. Turn detection understands pauses and filler words,
  so it does not cut in while you think.
- **Knows the sessions.** Status of every space, tab and agent; a short spoken summary of
  what a session printed; which agents are working, done or blocked.
- **Acts on them.** Sends an instruction to a session, answers an agent's question, opens
  a new session or switches the shown one, through Herdr's own commands (`herdr-app`, `hc`).
- **Asks back when it matters.** Sessions run with `--dangerously-skip-permissions`, so
  Hodor is the safety gate: read-only actions run at once, ordinary instructions go out
  after a short cancel window, risky ones need an explicit spoken confirmation.
- **Speaks first.** "Zoria is waiting for you", "Teachcraft finished, the gate is green."
- **One switch in Herdr.** A toggle in the window (and a key) turns the mode on and off
  and shows whether Hodor is listening.

## Names and the focus

A space may hold several sessions, so each has a spoken name of its own: the space alone
when it holds one agent (`Zoria`), else the space and the tab when the tab is a word
(`Home, test`), else the space and the start of the title (`Polaris, Сообщение от
романа`). Announcements, read-backs and the model use these names.

The focus is the one session of the conversation. Code sets it, never the model:

- the owner's words name exactly one session, or
- he speaks within 20 s of a session's announcement without naming another, or
- he says «да» to a read-back (it names the session in full).

While it holds, «скажи ей…», «прочитай», «что она ответила» go to that session. A send
to the session in focus goes out after the 3 s window; a send to any other session, or
with no focus, waits for «да». When the session in focus answers, Hodor tells the reply
without being asked (read as is up to 500 characters, retold when longer) and listens
for 40 s without the wake word. The focus is dropped after 3 minutes without a word
about it; a session that was sent something keeps it until it answers (30 minutes at most).

The first message of a conversation with an agent ends with a note that the owner is on
a voice link: do the work in full, answer briefly, in plain text in the message, no files
or tables (`VOICE_NOTE` in `core.py`). An answer like that can be read aloud as is. The
note goes once per conversation (again when the focus has been elsewhere), never to a
plain shell or as the answer to a blocked agent's question, and the read-back leaves it
out. `HODOR_VOICE_NOTE=0` turns it off.

## Rehearsals

    hodor record              the owner records the test phrases (`hodor record w-`: one set)
    hodor replay wake status  a dry run on recordings: the real pipeline, nothing is sent
    hodor replay --live --only t6d,t6g a.wav b.wav@40
                              really sends and hears the answers, but sees and touches
                              only the sessions named: a sandbox of throwaway sessions

`HODOR_IGNORE=t6d,t6g` makes the live Hodor leave such sessions alone meanwhile.

With `HODOR_DEBUG=1` and the output kept in a file, `uv run python
scripts/rehearsal_summary.py run.log -b` prints the run on one timeline (what was heard,
said, sent) and how long each answer took.

## On and off

    bin/hodor-switch on | off | toggle | status

starts or stops `hodor voice` as a background Herdr terminal named `hodor-voice` (`hc
read hodor-voice` shows what it heard and said) and prints `on`, `off` or `failed: <why>`
(no headphones, for one). Settings for the run are KEY=VALUE lines in
`~/.config/hodor/env`: `HODOR_IN`, `HODOR_OUT` (a part of the device name), `HODOR_DEBUG=1`
for the full log. Symlink the script into `PATH` and bind it in Herdr: the owner's glass
layout has a «Hodor on/off» label in its status bar and ⌘⇧H (`herdr-glass-status.hodor`).

When the headphones go away (taken off, out of range) the streams to them are dead:
Hodor goes quiet at once, labels his terminal `hodor=waiting` (the status bar shows
«Hodor: no headphones»), and when they are back starts again in the same terminal and
says «Я снова на связи». What sessions did meanwhile is not told afterwards: ask.
`HODOR_DEVICE_LIST=<file>` (a device name per line) stands in for the real list, to
rehearse this without taking them off.

## The speech allowance

Recognition and speech draw on one monthly ElevenLabs allowance (Starter: 40,000). `hodor
credits` prints how much is spent. While `hodor voice` runs it checks the account's counter
every 10 minutes, logs it, and says so once when 75, 90 and 97 percent are crossed; the
model has the figure too («сколько осталось озвучки?»).

## A local voice

ElevenLabs speech is paid and has a monthly allowance. `HODOR_TTS` in
`~/.config/hodor/env` puts a voice made on this machine in its place, free:

| `HODOR_TTS` | Voices (`HODOR_LOCAL_VOICE`) | A phrase takes | Notes |
|---|---|---|---|
| `silero` | eugene (default), aidar; baya, xenia, kseniya | 0.03 s | Silero v5, made for Russian; CC BY-NC |
| `piper` | dmitri (default), denis, ruslan; irina | 0.06 s | slips on some words |
| `say` | `HODOR_SAY_VOICE`, default Milena | 0.7 s | the macOS voice; turned down by ear |

Times are for an M4 Max; each phrase is synthesized whole and then played. Silero and
Piper read only Russian letters (Silero drops Latin words and digits without a sound),
so their text goes through `speakable`: session names in Cyrillic, numbers in words, no
quote marks. A name it spells badly gets a line in `speakable.SPOKEN`. The model files
live in `~/.local/share/hodor/tts` (`silero/v5_ru.pt`, `piper/ru_RU-<voice>-medium.onnx`
and its `.json`); a missing file is named at the start with where to get it. Recognition
still goes through ElevenLabs. Remove the line to go back.

How they were measured (speed, and words lost in a round trip through a local Whisper)
and the samples to compare by ear: `~/Downloads/work/hodor/tts-bench`.

## Two front ends, one core

Both are built and compared on the same Russian test scenarios:

| | A: ElevenLabs Agents | B: own Pipecat pipeline |
|---|---|---|
| Speech in | ElevenLabs Scribe v2 Realtime (inside Agents) | ElevenLabs Scribe v2 Realtime |
| Turn taking | ElevenLabs' own model | Silero VAD + Pipecat Smart Turn v3, local |
| Brain | Claude | Claude (Haiku 5.5 by default, Sonnet 5.5 for hard turns) |
| Speech out | ElevenLabs | ElevenLabs Flash, streaming |
| Pays | per connected minute | per hour of audio + per character |

The core (Herdr tools, confirmation gate, proactive announcements, wake word, the Herdr
toggle) is shared.

## Secrets

Keys never go into this repo. `src/hodor/secrets.py` takes a key from the environment or,
when unset, from its Bitwarden item (the vault must be unlocked: `bw unlock --raw >
~/.bw_session`). Claude needs no key: it runs on the Claude subscription through the Agent
SDK, and `ANTHROPIC_API_KEY` must stay unset.

## Model backend

`HODOR_BACKEND=subscription` (default) runs the model through the Agent SDK on the Claude
plan. `HODOR_BACKEND=api` calls the Claude API directly (`src/hodor/api_brain.py`), billed
per token to the Console organization; credentials come from `ant auth login`, never from
`ANTHROPIC_API_KEY` (the CLI removes it). Same model (`claude-haiku-5-5`), prompt, tools
and gate.

Measured 2026-12-10, 20 status questions each, end of the owner's words to the first
spoken sentence: subscription median 1.37 s, p90 1.68 s, worst 5.30 s; API median 0.88 s,
p90 1.14 s, worst 1.50 s. The API path has no CLI hop.

Those figures were taken with thinking off on the API, and with thinking off the model
reasons in its reply, which is spoken («Владелец просит сказать слово…»). Since
2026-12-11 the API path runs adaptive thinking at low effort (`HODOR_API_THINKING`),
which keeps the reasoning out of the reply. Whole turns without audio, 24 phrases, on a
fake fleet: API with adaptive thinking median 1.2 s, p90 2.2 s; subscription median
1.7 s, p90 2.7 s; API with thinking off median 0.9 s, p90 1.8 s, but it narrates.

## Calls (Tiho)

Tiho records calls, and Hodor's voice must not land in them. While Tiho reports a call
in `~/Library/Application Support/Tiho/call-state.json` (`call: true`, written by a
running Tiho), Hodor says nothing and hears nothing: the answer in flight is dropped,
the microphone stops before the wake word and before recognition, announcements are
held. When the call ends he is back as he was (awake or asleep) and tells what was held:
«Пока ты был на звонке: …». No file, a stale file, or a pid that is not Tiho: he works
as usual. `HODOR_QUIET_ON=listening` mutes for Tiho's whole listening window instead.

Tiho, in turn, does not count Hodor as a call: it excludes the process whose command
line contains `hodor voice` (`DETECT_EXCLUDE_CMD` in Tiho's `.env`). Keep that launch
command, or change the pattern there.
