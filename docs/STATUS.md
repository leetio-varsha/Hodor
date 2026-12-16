# Where the work stopped

Built and used on real sessions 2026-12-09 to 2026-12-11, parked on 2026-12-16. The author
now uses Claude Duet for everyday voice control. Nothing is broken: this page is for
picking it up again, or for lifting parts out.

## Works, used live

- Wake word, voiceprint, turn detection, speech both ways, from AirPods, started from a key
  in Herdr.
- Status questions, reading a reply aloud, dictating to a session, the focus, the 3 s
  window, «да» and the code word.
- Announcements, held while a conversation is on.
- Headphones off and on again: quiet, then back.

## Built, checked only in tests or rehearsals

| What | How it was checked |
|---|---|
| Dictation in several phrases stays one message; an unsure voice cannot cancel a waiting send; the focus survives a restart | tests |
| Silero and Piper inside Hodor | tests and runs without sound; nobody has listened to a conversation with them |
| The API backend | 24 typed phrases, never with audio |
| Staying silent during a call | a stand-in process, not a real call |
| The spoken allowance warning | a run with a lowered threshold |
| The voiceprint against other people | 21 synthetic voices; no real second speaker |

## Known rough edges

- A lone «да» is too short to score, so it counts as unsure; the send it starts may ask for
  a second «да».
- The first phrase after waking takes 3.8 s to answer; later ones about 2 s.
- Adding a risky word means adding a stem to a list in `gate.py`. False alarms were tuned
  from real use («письмо» and «деньги» count only next to a verb of sending or paying).

## Open decisions

1. **Which local voice.** Silero (Aidar lost the fewest words, Eugene is the default) is fast
   enough to replace the paid one; it has to be picked by ear:
   [`bench/tts/listen.html`](../bench/tts/listen.html).
2. **Local recognition.** Still ElevenLabs Scribe. Without a local replacement Hodor is not
   fully offline. Not investigated.
3. **Which backend.** The API is about half a second faster per turn and billed per token;
   the subscription stays the default.
4. **Without headphones.** Needs echo cancellation. Not started.
5. **Other languages.** The prompt, the wake word and the word lists would move into one
   file per language. Not started.

Dropped: a second front end on ElevenLabs Agents. It bills every connected minute, and the
own pipeline turned out good enough (the comparison is in [DESIGN.md](DESIGN.md)).

## Starting again

1. `uv sync && uv run pytest`
2. `scripts/fetch-models.sh` for the ear; `scripts/fetch-models.sh silero` for a local voice.
3. `uv run hodor enroll` if `~/.config/hodor/voice.npy` is gone or the microphone changed.
4. An ElevenLabs key with speech to text and text to speech allowed.
5. `uv run hodor chat` first: it shows whether Herdr's command line still speaks the same
   dialect (`herdr.py` is the only place that knows it). Then `hodor replay`, then
   `hodor voice`.

Pinned by `uv.lock`: Pipecat 1.18, the Agent SDK and sherpa-onnx are the parts most likely to
have moved on.
