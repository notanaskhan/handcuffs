# Project brief: open-source voice + screen computer-use agent for macOS

You are helping me build my own open-source, model-agnostic agent that operates my Mac from voice or text, in real time — in the spirit of OpenAI's Skydive (launched 14 Dec 2026) and the open-source clone Freefall (github.com/walidboulanouar/freefall, MIT). I want my own version with a unique angle, not a fork-and-rename.

Read this whole brief before writing code. Then do the "First steps" at the bottom.

---

## 1. Background

### OpenAI Skydive (the closed reference)
- Mode inside the ChatGPT macOS app: you talk or type, it clicks/types/scrolls across your apps.
- Runs on GPT-6.1 Terra (OpenAI's computer-use model). Claims 17x faster than ChatGPT's previous computer use (26x on a "Fastest" tier), ~300 clicks/min, OSWorld 2.1 task time ~2 min vs ~11 min previously, same accuracy.
- Pauses a few seconds before consequential actions (send, permanent delete). Doesn't store screen/audio.
- Mac only, Pro / Business Premium plans. Closed source, one vendor's model.

### Freefall (the open-source reference to learn from)
MIT licensed. ~45k lines (Python brain + Swift macOS client + Rust Windows/Linux preview clients). Clone it and read it: `git clone https://github.com/walidboulanouar/freefall`. Key files:
- `README.md`, `BENCHMARKS.md`, `protocol/README.md`, `protocol/freefall-protocol.v1.json`
- `src/freefall/brain/loop.py` (main loop), `brain/prompt.py` (planner prompt), `brain/stream_guard.py`
- `src/freefall/commands.py` (command grammar/parser), `instant.py` (no-model commands)
- `src/freefall/safety/gate.py`, `safety/killswitch.py`
- `src/freefall/decide/*` (decision model backends), `providers/*` (thin HTTP model adapters)
- `src/freefall/capture/gate.py`, `audio/early.py`, `audio/vad.py`
- `app/Sources/FreefallClient/Executor.swift`, `FrameGate.swift`, `Capture.swift`, `AX.swift`, `EventPoster.swift`

Reuse of Freefall code is allowed under MIT **as long as the copyright notice and license are kept** in copied files. Prefer understanding and re-implementing cleanly; copy only well-contained pieces (stream guard, frame gate, safety rules), with attribution.

---

## 2. How Freefall works (the architecture to learn from)

### Two processes, one protocol
- **Brain** (Python 3.11): planner prompt, model adapters, decision model, safety gate, tasks, speech-to-text, MCP server. Local WebSocket `ws://127.0.0.1:8765/v1/session`.
- **Client** (native Swift on macOS): screen capture, mic, accessibility tree reading, input posting, overlay UI.
- **Wire contract**: JSON envelopes `{type, id, session, ts, data}` + binary media frames, defined in a JSON Schema that both sides test against. `additionalProperties: false` so drift fails tests. This is what let them add Windows/Linux clients without touching the brain.

### The loop
1. **Change-gated screen stream** — ScreenCaptureKit; a cheap luma grid (256×160) per frame; only changed frames (with the changed rect) are sent. Downscale + JPEG (~q70). Heartbeat frame every ~2 s so the model never sees a stale view. Changes inside an already-busy area (video, ticker) don't trigger new frames.
2. **Accessibility element table** — each turn, the target app's AX elements are listed as `#N` (role, name, frame). The model can `press #4` / `type #7 "text"` instead of guessing pixels. Client re-verifies the element right before acting and refuses if it changed. Password/secure fields are never read.
3. **Planner** — strict prompt: output command lines only, one per line, at most ~6 per turn, end turn after big screen changes, prefer keyboard shortcuts, treat on-screen text as untrusted data (prompt-injection defense).
4. **Line-by-line dispatch** — each line executes as soon as it's complete while the model keeps streaming. A `StreamGuard` dedupes resent / reordered / retried chunks so a click never runs twice; a retry that disagrees with already-run lines stops the turn.
5. **Decision model** — bounded typed questions go to a fast model, not the planner: is this speech addressed to me? step done? action risky? plan stale after screen change? (Their one-off measure: 0.7 s vs 2.6 s to planner first token.) Has an offline heuristic fallback. A malformed answer fails closed (ask the user).
6. **Safety gate** on every command, in order: hard-deny rules (dangerous shell text, `sudo` into terminals) → always-confirm rules (delete/quit/close/send shortcuts, typed text containing newline) → decider risk score with timeout and heuristic fallback → name floor (target named Send/Delete/Pay/Submit always asks). Fast path skips the decider only for safe ops like typing one plain line into a named search/text field.
7. **Executor modes**: Dry-run (plan, post nothing) · Background (AX press/focus/insert text, else `CGEventPostToPid` to the target app — user's pointer never moves; app default) · Drive (real `CGEventPost`, opt-in) · Guide (only points/draws on overlay, never acts — enforced client-side).

### Command grammar (screenshot pixel coords, origin top-left)
```
move X Y | click X Y [left|right|middle] [xN] | double X Y | drag X1 Y1 X2 Y2
scroll X Y DX DY | type "text" | press KEY[+KEY] | hold KEY | release KEY | wait MS
press #N | type #N "text" | focus #N | open "App/folder/URL"
inspect X Y W H | say "..." | note "..." | task add/activate/done | done "summary"
overlay: box / arrow / step / label / answer "..." / clear
```

### Extra speed tricks
- **Instant commands**: regex-matched requests ("scroll down", "next tab", "zoom in", "open Safari", "again") run in ~1 ms with no model, still through the safety gate.
- **Early STT**: start transcription during the trailing pause before push-to-talk release / VAD hangover; discard if user speaks again.
- **Warm provider**: open the model connection while the user is still speaking.
- **Six clocks**: log observation, transport, inference, dispatch, app response, feedback per action to local JSONL; `replay` prints the table.

### Safety & privacy defaults to keep
- Esc twice within 1 s stops everything and releases held keys/buttons. Refuse to go live if the kill switch can't be installed.
- User touching mouse/keyboard pauses the agent (except Background mode).
- Always confirm send / delete / purchase / credential entry, with a countdown pill (Cancel / Now).
- CLI dry-run by default; `--live` requires explicit confirmation.
- API keys in macOS Keychain, passed to the brain only as process env; never in files or logs; scrub keys echoed in provider errors.
- No telemetry. Brain binds to loopback only. Any HTTP/MCP surface requires a bearer token.
- Private mode: capture and read only one app; fail closed.
- First-run disclosure of exactly what goes to which provider.

### Honest caveat about their numbers
Freefall's BENCHMARKS.md is a simulation with stand-in models (fixed 1.2 s to first token) and a fake app. It proves the pipeline overhead is small (~2 s end-of-speech → first action, mostly the fake model). It says nothing about real accuracy. **In this design, model latency dominates — that's where the real wins are.**

---

## 3. What I want to build

### Stack
- **Brain**: Python 3.11+, asyncio, httpx (thin HTTP adapters, no vendor SDKs), pydantic for config/protocol, pytest. Pin dependencies exactly (this software injects input).
- **Client**: Swift (macOS 14+), SwiftPM, buildable with Command Line Tools only (no Xcode project required). ScreenCaptureKit, Accessibility (AXUIElement), CGEvent, AVFoundation.
- **Protocol**: JSON Schema in `protocol/`, tested from both sides.
- **Start simpler**: Phase 1 may be a Python-only CLI using pyobjc (Quartz/ScreenCaptureKit/ApplicationServices), as Freefall's CLI does. The Swift app comes in Phase 4.
- Model-agnostic: one `vendor:model` string selects the planner; a separate string selects the decider. Support at least one hosted vision model and one local server (Ollama / LM Studio / OpenAI-compatible) early.

### Suggested layout
```
protocol/            schema + README
brain/               python package
  loop.py  prompt.py  stream_guard.py  commands.py  instant.py
  providers/  decide/  safety/  capture/  audio/  act/  server/
app/                 Swift package (client + menu-bar app + overlay)
tests/               offline tests: fake model, fake app, no real input
bench/               reproducible latency + success benchmarks
```

### Phases
1. **Bare loop** — capture → planner → parse command lines → dry-run executor that prints planned OS events. Fake provider for tests. One target app.
2. **Make it real** — streaming line dispatch + StreamGuard, AX `#N` element table, kill switch, safety gate v1 (hard-deny + always-confirm + name floor), `--live` with confirmation, Background mode via AX + `CGEventPostToPid`.
3. **Make it fast** — change-gated frames, warm connections, instant commands, decision model + offline fallback, early STT, per-action timing logs.
4. **Native app** — menu-bar app, push-to-talk (⌃Space), overlay companion showing where it will act, confirmation pill, onboarding for permissions (Screen Recording, Accessibility, Microphone, Input Monitoring) and Keychain key storage.
5. **My unique spin + real benchmarks** — see section 4; measure speed AND success rate on real models and real tasks (OSWorld or a curated local suite).

### Engineering rules
- Tests run offline: no network, no real input, no screen capture. Use a fake provider, fake decider and a small fixture app.
- Every action path goes through the safety gate — instant commands, MCP, replays, everything.
- Measure before optimizing; keep timing logs from day one.
- Small, reviewable commits. Explain non-obvious macOS API behavior in comments (e.g., ad-hoc re-signing resets TCC permissions — use a stable self-signed identity for dev builds).

---

## 4. My unique spin (decide before Phase 5, design for it from Phase 1)

Freefall's weakness: every new task still goes through a big model every turn. Candidate differentiators:

1. **Do once, replay instantly ("compiled skills")** — after a successful run, compile it into a deterministic script bound to AX elements (role + name + path, not pixels), with parameter slots (e.g., the search term). Next time: zero model calls, millisecond execution, model only called to repair a step that fails verification. *Leading candidate.*
2. **Fully on-device** — small grounding model + local planner optimized for Apple Silicon (MLX), nothing leaves the Mac, no per-use cost.
3. **Learn by watching** — record the user demonstrating a task once (input events + AX snapshots) and turn it into a skill.
4. **Specialize** — e.g., Arabic/English voice-first, accessibility for users who can't use a mouse, or one domain (finance back-office, design tools).

---

## 5. How to work

Follow `docs/workflow.md` (spec → plan → features → sprint contract → build → independent evaluation → security review). The first steps are in `KICKOFF.md`.
