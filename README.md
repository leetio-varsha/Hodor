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
p90 1.14 s, worst 1.50 s. The API path has no CLI hop and thinking is reliably off there
(the subscription CLI kept thinking despite `thinking: disabled`).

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
