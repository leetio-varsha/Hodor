# Hodor

A hands-free voice assistant for the agent sessions running in [Herdr](https://herdr.dev).
Say "Hey Hodor", ask what the sessions are doing, tell one of them what to do next, and
hear the answer. Hodor also speaks up on its own when an agent finishes or waits for you.

Status: the core works in a text console and by voice (front end B, no wake word yet). Design: [docs/DESIGN.md](docs/DESIGN.md).

## Try it (text, no voice yet)

```sh
uv sync
uv run hodor sessions   # what every session is doing
uv run hodor chat       # talk by typing; announcements appear as they happen
uv run hodor watch      # only the announcements
uv run hodor voice      # by voice: microphone + headphones (needs portaudio: brew install portaudio)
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
