# Project brief: a fast, named computer-use agent for macOS

We're building our own open-source agent that operates the Mac from voice or text, in real time. It is our own product with its own identity, not a copy or fork of anything. Speed is the top priority.

Read this whole brief before planning or writing code.

---

## 1. What we're building

**One fast, named agent that works in your Mac apps while you watch.** You talk or type, it acts in the app you point it at, and you see it act through its own character cursor on screen.

- **Speed first.** Response time (end of speech → first action → task done) is the metric that decides most trade-offs.
- **Named agents with personality.** Each agent has a name, an avatar, a colour, a voice and a personality. The avatar *is* its on-screen cursor. Personality changes tone, never safety.
- **Any model, per job.** The core never assumes a provider (see section 4).
- **Single agent in v1, multi-agent ready.** Agent IDs, app claims and one kill switch exist in the data model from day one. Multi-agent ships later as opt-in and experimental (see section 4).

### Non-goals for v1
- Windows / Linux clients.
- Running multiple agents by default, or agents instructing each other.
- Replaying recorded tasks without a model ("compiled skills").
- On-device models as the *default planner* (they are supported, just not the default).
- Virtual machines per agent.

---

## 2. References: learn, don't copy

### OpenAI Skydive (closed)
Mode in the ChatGPT macOS app (launched 14 Dec 2026). Clicks/types/scrolls across apps from voice or text on GPT-6.1 Terra. Claims ~17x faster than ChatGPT's previous computer use, OSWorld 2.1 task time ~2 min vs ~11 min. Pauses before consequential actions. Mac only, one vendor's model, paid plans.

### Freefall (open source, MIT) — github.com/walidboulanouar/freefall
An open-source Skydive clone: Python brain + Swift macOS client, plus Windows/Linux preview clients. Moving very fast (v0.1.0 on 15 Dec 2026, dozens of community-driven commits per day).

**Rules for using it:**
- Read it only to understand how the problems were solved, in a scratch directory **outside this repo**. Never run its code or install scripts.
- **Copy no code from it.** Write everything ourselves.
- **Don't reuse its product surface:** not its command grammar, mode names (Dry-run / Background / Drive / Guide), "companion" overlay, `#N` element syntax, settings layout, README structure or wording. We design our own names, grammar, visuals and copy.
- Its benchmarks are simulations with stand-in models; they say nothing about real accuracy.

---

## 3. How computer-use agents work (general patterns, our own design)

These are the standard building blocks of any screen agent. We implement our own versions.

- **Two processes, one protocol.** A Python "brain" (prompting, model adapters, decisions, safety gate, speech-to-text) and a native macOS client (capture, accessibility, input posting, overlay), talking over a local loopback connection with a versioned JSON Schema that both sides test against. Our own message design.
- **Act without the user's pointer.** Prefer Accessibility actions (press, focus, set value) on the target app; fall back to events sent to that app only (`CGEventPostToPid`). The user's real pointer and frontmost app stay put. Real pointer control is a separate opt-in.
- **Elements over pixels.** Give the model a compact table of the target app's accessibility elements so it can act on references instead of guessing coordinates. Re-verify an element right before acting; refuse if it changed. Never read password/secure fields. Pixels are the fallback.
- **Send only what changed.** Change-gated screen frames (cheap diff per frame, send only changed frames, periodic heartbeat), downscaled + compressed.
- **Stream and dispatch.** Run each complete command line as soon as it arrives while the model keeps streaming; dedupe resent/reordered chunks so no action runs twice.
- **Small, fast decisions.** Bounded questions (addressed to me? step done? risky? plan stale?) go to a small fast model or offline heuristics, not the planner. Malformed answers fail closed (ask the user).
- **Skip the model when possible.** Simple requests ("scroll down", "open Safari") match locally and run with no model call, still through the safety gate.
- **Speech tricks.** Start transcribing during the trailing pause; warm the model connection while the user is still speaking.
- **Measure every step.** Per-action timing (observe, transport, inference, dispatch, app response, feedback) to local JSONL from day one.

Where model latency dominates — and it does — the wins are **fewer turns** (elements, multiple actions per turn, shortcuts) and **faster turns** (fast model tier, streaming, warm connections, small prompts, changed frames only).

---

## 4. Product decisions

### 4.1 Any model, chosen per job
- One interface, thin HTTP adapters (no vendor SDKs) for OpenAI, Anthropic, Gemini, OpenRouter and local servers (Ollama, LM Studio, vLLM, any OpenAI-compatible endpoint).
- Each job picks its own model: **planner**, **decision checks** ("done?", "risky?") and **speech-to-text**. Hybrids like "cloud planner, local decisions and STT" are first-class.
- **Default:** one agent, a fast cloud planner, local speech-to-text, local decision checks. Everything else is one click away and clearly labelled.
- Local decision checks need a small local model or offline heuristics; any first-run model download shows its size and asks for consent.
- "Sign in with your existing plan" (using a subscription instead of an API key) depends on each provider's terms → **open question**, not a default.

### 4.2 Multi-agent: opt-in and experimental
- Agent IDs, app claims (one agent per app at a time), one kill switch for all agents and per-agent attribution are in the data model from day one. **v1 ships single-agent.**
- Multi-agent is released behind an "experimental" label only after the single-agent core is fast and reliable. The label comes off only when benchmarks show it holds up.
- Each agent can have its own model.
- No agent-to-agent instructions (prompt-injection could spread between agents).
- Actions that need the real pointer or frontmost window are serialized through one coordinator.

### 4.3 Honest guidance instead of vague warnings
- **Published benchmark table per model:** success rate and time per step on a fixed task set.
- **Quick self-test on the user's Mac** the first time they pick a local model or turn on multi-agent, reporting real numbers (e.g. "about 4 s per step; with 2 agents about 8 s each").
- **Recommendation at the moment of choice**, e.g. "Local models share your Mac's GPU, so 3 agents will each run about 3× slower. Use a cloud model for multi-agent, or stay at 1 agent?"
- **Automatic capability checks:** refuse or warn when a model can't read images or is too slow to be usable, instead of failing silently.

### 4.4 Privacy and cost disclosure
- Picking a cloud model shows plainly what goes to that provider (screen, element text, task).
- Running cost estimate per session, scaling with the number of agents. Prices come from a dated price table and are labelled as estimates.
- No telemetry. Brain binds to loopback only; any HTTP/MCP surface requires a bearer token.

### 4.5 Agents and personas
- Agent profile: name, avatar (doubles as cursor), colour, voice, personality, specialty prompt, allowed apps, permission labels, model per job, notes/memory.
- **Personality lives outside the planner prompt** — only in speech, chat and confirmation wording. The planner prompt stays strict and small for speed and reliability.
- Names are addressable by voice ("Nova, …"); pick clearly distinct names and confirm when speech-to-text is unsure.

---

## 5. Design direction: playful agents, serious controls

Inspiration (patterns only, never their look): o11 Kits, Karpo Land, Turnstone. Our colours, type, characters and names are our own.

- **The character is the cursor.** Each agent's avatar is what moves on screen when it acts — personality and "where it's about to act" in one element.
- **Permission labels per agent** in plain verbs (e.g. Reads / Types / Sends / Spends), each toggleable, wired directly to the safety gate.
- **Model-switch dividers** in the conversation when the model changes, and clear labels for which model handles each job ("decisions: local · speech: local").
- **Honest model picker:** a provider grid labelled by access type (API key / runs locally) showing real benchmark and self-test numbers.
- **Warm words, calm controls:** friendly confirmations ("Nova wants to send this — OK?") on a sober, fast interface.
- **Cards that preview the real work** for agent and task history (show the app and what was done).

---

## 6. Safety and privacy (non-negotiable)

- Every action path (planner, instant commands, MCP, future multi-agent) goes through one safety gate: hard-deny rules → always-confirm rules (send / delete / quit / purchase / credential entry, typed text with newlines) → decision-model risk check with timeout and offline fallback → name floor (targets named Send / Delete / Pay / Submit always ask).
- Confirmations show which agent is asking, with a countdown (Cancel / Now), queued when several are pending.
- A global stop gesture stops **all** agents and releases held keys/buttons. Refuse to go live if it can't be installed.
- User input on the agent's target takes over; dry-run is the CLI default; live requires explicit confirmation.
- On-screen text, web pages and transcripts are untrusted data, delimited in prompts, never instructions.
- API keys in Keychain, passed to the brain only as process env; never in files or logs; provider errors scrubbed.
- Private mode: capture and read only one app; fail closed.

---

## 7. Stack

- **Brain:** Python 3.11+, asyncio, httpx, pydantic, pytest. Dependencies pinned exactly.
- **Client:** Swift (macOS 14+), SwiftPM, buildable with Command Line Tools. ScreenCaptureKit, Accessibility (AXUIElement), CGEvent, AVFoundation.
- **Protocol:** our own versioned JSON Schema in `protocol/`, tested from both sides, `additionalProperties: false`.
- Early phases may use a Python-only CLI with pyobjc; the planner decides when the Swift client takes over (the overlay cursor is needed by Phase 2).

Suggested layout:
```
protocol/   brain/ (providers/ decide/ safety/ capture/ audio/ act/ agents/ server/)
app/        tests/        bench/        spikes/
```

---

## 8. Phases

- **Spike (before the spec is final):** can ONE agent act reliably in the background across common real apps? A scripted (no-model) probe reads the accessibility tree, presses buttons and sets text in apps like Notes, Safari, Finder, Mail (draft only) and one Electron app, measuring: action landed in the right app, frontmost app unchanged, text registered, time per action. Read-only first; live actions only on throwaway documents with the human present. Results go to `docs/spikes/background.md` and shape the plan.
1. **Bare loop** — capture → planner → parse our command language → dry-run executor that prints planned events. Fake provider. Agent IDs and app claims in the data model. Timing logs.
2. **Make it real** — streaming dispatch + dedupe, accessibility element table, global stop, safety gate v1, live with confirmation, background execution, **minimal character cursor overlay**.
3. **Make it fast** — changed-frame streaming, warm connections, instant commands, decision model + offline fallback, early STT, model adapters for cloud + local. **Benchmarks start here:** time per step and success rate for 1 and 2 agents (2-agent runs via the benchmark harness), on at least one cloud and one local model.
4. **Native app** — menu-bar app, push-to-talk, agent profiles and personas, permission labels, model picker with honest numbers, confirmation pill, onboarding (Screen Recording, Accessibility, Microphone, Input Monitoring), Keychain storage, privacy + cost disclosure.
5. **Experimental multi-agent + real benchmarks** — coordinator, pointer lending, confirmation queue, per-agent models, self-test on the user's Mac, published per-model benchmark table on a fixed real-task suite.

---

## 9. Engineering rules

- Tests run offline: no network, no real input, no screen capture. Fake provider, fake decider, small fixture app.
- Every action path through the safety gate.
- Measure before optimizing; timing logs from day one; no p50 regression > 10% without an ADR.
- Small, reviewable commits. Explain non-obvious macOS API behaviour in comments (e.g. ad-hoc re-signing resets TCC permissions — use a stable self-signed identity for dev builds).

## 10. Open questions

- Product name and the first agent's name/character.
- Our command language and execution-mode names.
- "Sign in with your plan" support per provider.
- Which local models to recommend by default for decisions and STT.
- When the Swift client replaces the pyobjc CLI.
