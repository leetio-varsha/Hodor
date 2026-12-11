# Hodor design

The decisions of 2026-12-09 and what came of them. Facts about outside services carry a
source; anything not checked is marked "unverified". The sections below "State" are the
plan as it was written; where the build went another way, a line says so. How to use
what exists is in the README.

## State on 2026-12-11

Front end B is the one in use; front end A was not built (deferred by the owner).

| Planned | Built |
|---|---|
| Wake word: Porcupine or openWakeWord | A local Russian recognizer (sherpa-onnx, Vosk small ru) listens for «Ходор»; Porcupine was dropped (its free tier is not for this use, the owner chose open source). `listen.py` |
| — | Only the owner's voice gives commands: a voiceprint (wespeaker CAM++), thresholds 0.40 / 0.50 (0.35 / 0.45 while debugging), on a profile of 23 of his phrases. A voice that is only "probably his" makes every send wait for «да» |
| Session window on the wake word | Awake for 40 s after the wake word or the last exchange; the cloud speech-to-text gets audio only then |
| Sessions named by space | Every session has a spoken name of its own, and the conversation has a focus: one session, set by code. `focus.py`, README "Names and the focus" |
| Level 1 for an ordinary instruction | Level 1 only for a send to the session in focus; any other send waits for «да» with the full name read out |
| Sent as Hodor's terminal | Sent as the owner typed it (no `<hc from>` mark): agents refused to act on a peer's message. Hodor's gate is then the only guard |
| — | A session in focus that answers is told without being asked; its first message carries a note asking for a short answer in plain text |
| — | Speech while awake but not for Hodor (talk in the room) is dropped by code, not by the prompt |
| Herdr toggle with off / listening / thinking / speaking | `bin/hodor-switch`, a label in the glass status bar (off / on) and ⌘⇧H. The finer states are not shown |
| Voice Brian | Voice George, picked by ear |
| — | Speech allowance counter with spoken warnings. `credits.py` |
| — | Rehearsals: the owner's recorded phrases played as the microphone, dry or against throwaway sessions. `rehearsal.py`, `scripts/rehearsal_summary.py` |
| Hodor mutes on a call | Reads Tiho's call state; checked by rehearsal only, not on a real call |

Measured end to end on the owner's recordings (subscription, Haiku, effort low; from the
end of his phrase to Hodor's first sound): first phrase 3.8 s, a send mid-dialogue 2.0 s,
a status question 1.6 s; speech-to-text is 0.2-0.4 s of that. The model call was the slow
part: the Agent SDK client loaded every connector of the account (405 tools, ~325,000
tokens a call) until `strict_mcp_config` cut it to Hodor's six tools (~5,000 tokens).

Still open: see the end of this file.

## Goal

As hands-free as possible: no key presses in normal use. Talk to the agent sessions in
Herdr, hear answers, get told when an agent needs attention.

## Pipeline

```
mic -> wake word (local) -> VAD + turn detection -> speech-to-text
    -> Claude with Herdr tools + confirmation gate
    -> text-to-speech (streaming, interruptible) -> speakers
```

- **Wake word, local and free:** "Эй, Ходор" (two syllables alone would misfire more;
  unverified, to measure). Candidates (neither was used, see State): Picovoice Porcupine (custom word in its Console,
  needs an AccessKey) or openWakeWord / livekit-wakeword (open; on Apple Silicon use the
  TFLite backend, the ONNX one returns near-zero scores, openWakeWord#336).
- **Session window:** the cloud connection opens on the wake word and closes after
  20-30 s of silence. This is what keeps the bill sane (see Costs).
- **Turn detection:** a fixed silence threshold interrupts on "эээ...". Front end B uses
  Pipecat Smart Turn v3 (audio model on raw PCM, hears intonation and fillers, BSD-2);
  front end A uses ElevenLabs' own turn-taking model.
- **Barge-in:** speaking while Hodor talks stops its speech.
- **Echo:** headphones first; macOS voice-processing echo cancellation later.

## Brain and tools

Claude through the **Claude Agent SDK on Yuri's Claude subscription**, not an API key. Since
2026-06-15 Pro/Max plans carry a monthly Agent SDK credit that covers the Agent SDK and
`claude -p` (https://support.claude.com/en/articles/15036540-use-the-agent-sdk-with-your-claude-plan);
API keys are for products serving other people
(https://code.claude.com/docs/en/legal-and-compliance). Hodor is personal, so the
subscription fits. `ANTHROPIC_API_KEY` must stay unset, or the SDK bills the API instead.

One persistent `ClaudeSDKClient` session, no built-in tools, no settings files
(`setting_sources=[]`), no account connectors (`strict_mcp_config`), a system prompt. Default `haiku` at effort `low`; `sonnet` for
long output summaries or ambiguous commands.

### Measured latency (2026-12-09, `scripts/latency_probe.py`, Agent SDK 0.2.190)

Short spoken-style Russian turns, time to the first text token:

| Model | effort default | effort low |
|---|---|---|
| claude-haiku-5-5 | 0.9-1.6 s, one 5.6 s outlier | 1.0-1.2 s, one 2.2 s |
| claude-sonnet-5-5 | 1.2-2.5 s, one 6.3 s outlier | 1.3-2.0 s |

First connect ~4 s cold, ~0.2 s warm (once per Hodor start). Expected voice-to-voice with
Haiku/low: speech-to-text finalisation + ~1.1 s + first TTS audio, roughly 1.5-2 s; to
measure end to end. Note: with `setting_sources=[]` a Sonnet answer still addressed Yuri by
name, so some account or memory context reaches the session anyway (cause unverified).

Tools over Herdr's CLI:

| Tool | Under the hood |
|---|---|
| `list_sessions` | `herdr-app ls` (spaces, tabs, terminals, agent status) |
| `read_session(terminal, lines)` | `hc read <t> --lines N` |
| `send_to_session(terminal, text)` | `hc send <t> "<text>"` — through the gate |
| `open_session(space, folder, argv)` | `herdr-app do tab.new ...` |
| `show(space/tab)` | `herdr-app do space.select / tab.select` |

## Confirmation gate

Sessions keep `--dangerously-skip-permissions`; Hodor is the gate. Code rules set the
floor; the model may raise a level when unsure, never lower it below the rule.

| Level | Covers | Behaviour |
|---|---|---|
| 0 Run | status, summaries, switching spaces/tabs, opening a session | at once |
| 1 Cancel window | an ordinary instruction to a session ("tell Zoria to continue") | reads back "sending to Zoria: ...", sends after 3 s; "stop"/"no" cancels |
| 2 Ask | answering an agent's question in a session (choice menus, plan approval) | reads back target and exact text, waits for "yes" |
| 3 Code word | merge, push, deploy, prod, delete, reset/force/drop, migrations, messages to people (Slack, Jira, Telegram), money | reads back action and target, waits for "подтверждаю"; a plain "yes" does not count |

Level 1 becomes 2 when the transcript has low confidence, when two sessions match the
target, when the text to send is a paraphrase rather than what was said, when the voice
is only probably the owner's, or when the target is not the session in focus.

## Herdr integration

(As planned; what was built is in State.) Only a switch in Herdr: a toggle in the glass layout (a button plus a key) that turns the
mode on and off and shows the state (off / listening / thinking / speaking). It talks to the
Hodor process; the voice pipeline runs outside Herdr (a mod cannot open the microphone).
Proactive announcements watch agent status through `herdr-app ls`.

## Costs (third-party figures, Oct-Dec 2026; check elevenlabs.io/pricing)

- ElevenLabs plans: Free 0, Starter $6, Creator $22, Pro $99, Scale $299 a month;
  agent minutes included 15 / 75 / 275 / 1,238 / 3,738; $0.08/min beyond, LLM extra.
- Scribe v2 Realtime $0.39/hour; Flash TTS $0.04-0.05 per 1,000 characters.
- Claude (Anthropic API, per 1M tokens in/out): Haiku 5.5 $0.10 / $0.50,
  Sonnet 5.5 $2 / $10.
- Estimate at ~1 h of talk per working day: A ≈ $110-135/month, B ≈ $25-50/month.
- **Trap:** A bills every connected minute. Left connected all day (8 h x 22 days) that is
  ~10,500 min ≈ $850/month. Hence the wake word + session window in both front ends.

## Core (built 2026-12-09, text console)

- `src/hodor/herdr.py`: sessions from `hc ls` + `hc get` (status, the agent's own status line,
  title, space/tab); `hc read`, `hc send` (with `--force` only for a blocked agent, after
  confirmation), `herdr-app do pane.focus`, `herdr-app do tab.new`; `hc events` stream.
  Hodor's own terminal (`HC_TERMINAL_ID`) is never listed, read or written to.
- `src/hodor/gate.py`: the four levels; risky stems (ru/en) with safe look-alikes
  (продолжай is not прод); the user's answer is parsed by code: "да" at level 2, only
  «подтверждаю» at level 3 (a plain "да" there gets a reminder and the action keeps waiting),
  any "нет/стоп" cancels; a pending action expires after 45 s; a non-answer drops a level
  2-3 action. 40 tests.
- `src/hodor/core.py`: one persistent Agent SDK session with five in-process tools
  (list/read/send/show/open). Tools that act only queue a `Pending`; Hodor speaks the
  read-back itself and the model's words after queuing are dropped. The prompt forbids
  replacing Yuri's request with another command (seen in testing: a merge request turned
  into a "safe" status check).
- `src/hodor/announcer.py`: a session turning done / blocked / error, held for 2 s, is
  announced with its status line; the same message is not repeated within 60 s.
  `hc events` sends one snapshot `{"terminals": [...]}`, then JSON-RPC notifications
  `{"method": "event", "params": {"terminal", "type", "data", "seq"}}` per fact change
  (status, title, labels, ...) and `heartbeat` every 15 s; on a `status` event the session is
  re-read with `hc get`. Checked live: a probe agent stuck on the folder-trust dialog was
  announced as "... ждёт тебя: trust this folder".

Checked against a sandbox terminal: read-only questions, a level-1 send that ran after the
window, a level-3 merge that waited for the code word and was cancelled.

## Voice, front end B (2026-12-09)

`src/hodor/voice.py`, Pipecat 1.18: LocalAudioTransport -> ElevenLabs Scribe v2 Realtime
(ru) -> LLMUserAggregator (Silero VAD; default stop strategy = Smart Turn v3) -> a sink that
drops context frames -> ElevenLabs Flash v2.5 (voice George, `HODOR_VOICE`) -> output.
`on_user_turn_stopped` feeds the text to the core; `say` queues a `TTSSpeakFrame`. Barge-in
comes from the aggregator's interruptions. A session ends after `HODOR_IDLE` s (300) without
speech or on «Ходор, спи».

First live run: the whole chain worked, and it showed why the wake word comes first: the
microphone took in a conversation in the room, sent it to Scribe and Claude, and Hodor
answered it. Stopgap: the prompt tells Hodor to stay silent on speech not meant for him
(checked in text). Also fixed: Hodor spoke in the feminine; now masculine, no name.


1. Core: Herdr tools, gate, announcements (done, text); wake word and the Herdr toggle next.
2. Front end A on the core (ElevenLabs agent; Claude as its LLM — whether Claude is in
   ElevenLabs' model list or needs the custom-LLM route is unverified).
3. Front end B on the core (Pipecat; start from kwindla/macos-local-voice-agents and swap
   in Claude, Scribe and ElevenLabs TTS).
4. Same Russian scenario set for both: hesitations ("эээ, скажи... нет, Зории"),
   barge-in, wrong-session ambiguity, latency voice-to-voice.

## Open

- Not yet tried by the owner at the microphone: the focus, replies told on their own, the
  room-talk filter, the switch with his headphones, the spoken allowance warning.
- The voiceprint was measured against synthetic voices only; real other speakers are
  still to be measured.
- What a running Hodor does when the headphones go away.
- «письм» is a risky stem, so drafting a letter asks for the code word.
- Latency below ~2 s needs the API backend (kept optional; it speaks its reasoning aloud
  and needs a prompt fix first).
- Front end A, a real call with Tiho, and work without headphones (echo cancellation):
  deferred.

## Sources

- Claude voice mode uses ElevenLabs for TTS:
  https://the-decoder.com/anthropics-claude-uses-elevenlabs-technology-for-speech-features-rather-than-an-in-house-model/
- Claude voice mode update 2026-07-23 (models, tools, languages; no Russian):
  https://claude.com/changelog/voice-mode-models-tools-languages
- Pipecat Smart Turn: https://github.com/pipecat-ai/smart-turn
- LiveKit turn detector: https://pypi.org/project/livekit-plugins-turn-detector
- Scribe v2 Realtime in Agents: https://elevenlabs.io/blog/scribe-v2-realtime-in-elevenlabs-agents
- Local Pipecat voice agent on macOS: https://github.com/kwindla/macos-local-voice-agents
- Wake words: https://picovoice.ai/docs/porcupine/ ,
  https://github.com/livekit/livekit-wakeword ,
  https://hermes-agent.nousresearch.com/docs/user-guide/features/wake-word
- Pricing: https://www.cloudzero.com/blog/elevenlabs-pricing/ ,
  https://www.stork.ai/blog/elevenlabs-agents-pricing-2026 ,
  https://www.stork.ai/blog/elevenlabs-speech-to-text-scribe-2026
