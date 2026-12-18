# Product spec (WHAT and WHY)

Status: **approved by the human 2026-12-16** (decisions in plan.md § 13) · Inputs: `docs/project-brief.md`, `docs/spikes/background.md` (findings 1–19), ADR 0001.
HOW lives in `docs/plan.md`. Definition of done lives in `docs/features.json`.

> **Open questions for the human:** this spec uses placeholder names and a few proposed product choices. Each one is listed, with the proposal and the alternatives, in **plan.md § 13 "Open questions for the human" (Q1–Q21)**. The ones that change user-facing behaviour here: product/agent name (Q1), mode names (Q2), command language (Q3), confirmation tiers (Q6), stop gesture (Q7), default speech-to-text and decision models (Q8–Q10), bring-forward default (Q11), success-metric numbers (Q20), history retention (Q21).

The product is **handcuffs**. **`<Agent>`** is the first agent's placeholder name (e.g. "Nova" in examples), to be named before Phase 4. **Rehearsal** is the user-facing name for what engineering docs call *dry-run* (the brief forbids reusing Freefall's mode names; Q2).

---

## 1. Problem and promise

People want to say "add these three items to my shopping note and send Sam the link" and watch it happen in their own apps, fast, without giving up their keyboard and pointer, and without the agent doing something they did not want.

Promise: **one fast, named agent that works inside your Mac apps while you keep working.** It acts behind your windows through accessibility, shows where it is acting with its own character cursor, asks before anything consequential, and stops instantly when you tell it to.

Why speed first: from the brief, end-of-speech → first action → task done decides most trade-offs. Every design choice below favours fewer model turns and faster turns.

## 2. Users and context
- Mac users (macOS 26+, Q12) who talk or type a task while working in another app.
- Developers/tinkerers who pick their own models (cloud, local, hybrid) and want honest numbers.
- Single agent in v1. Multi-agent is experimental, opt-in, later (Phase 5).

## 3. User stories

### Core loop
- **US-1 Talk or type a task.** As a user I hold the push-to-talk key (or type in the CLI/menu bar) and say "<Agent>, add milk to my shopping note". The agent acts in Notes without moving my pointer or changing my frontmost app.
- **US-2 See where it acts.** I see the agent's avatar (its cursor) glide to each element just before it acts, in the agent's colour, never intercepting my clicks.
- **US-3 Instant simple commands.** "Scroll down", "open Safari", "undo that", "stop" run immediately with no model call, still through the safety gate.
- **US-4 Multi-step tasks.** The agent plans several actions per turn, runs each as soon as it is planned, checks each result, and re-plans only when something didn't land.
- **US-5 Honest outcome.** When the task ends I get a short result: done / partly done / could not do it, with what changed and in which app.

### Safety and control
- **US-6 Rehearsal by default.** A new install and the CLI start in Rehearsal: the agent shows exactly what it *would* do and posts nothing. Live requires an explicit, confirmed switch, per session.
- **US-7 Stop everything.** One global stop gesture (proposal: Esc twice within 1 s, Q7) or the Stop button stops all agents immediately and releases any key or button the agent was holding.
- **US-8 Asked before consequences.** Before send / delete / quit / purchase / credential entry / multi-line typed text, or pressing anything named Send, Delete, Pay or Submit, the agent asks: "<Agent> wants to send this — OK?", showing the agent, the app, the target and the text.
- **US-9 Taking over.** If I start using the app the agent is working in, the agent pauses and asks whether to continue.
- **US-10 Undo what it typed.** "Undo that" restores text the agent changed, using its own journal. The agent never tells me to press ⌘Z for its edits (spike finding 10/18: most apps don't register them).
- **US-11 Honest about reach.** If the target window is on another Space, full-screen, minimised or parked off-stage, the agent says so and offers to bring it forward briefly (ADR 0001) instead of failing silently. It never changes my system settings (e.g. Stage Manager).
- **US-12 Private mode.** I can restrict the agent to one app: it reads and captures only that app, and refuses anything else.

### Agents, models, honesty (Phase 3–5)
- **US-13 Named agents.** I can give an agent a name, avatar, colour, voice, personality, allowed apps and permission labels (Reads / Types / Sends / Spends). Personality changes wording only.
- **US-14 Any model per job.** I choose a model for the planner, for decision checks and for speech-to-text independently, and always see which model does which job ("decisions: local · speech: local").
- **US-15 Honest numbers.** The model picker shows real benchmark and self-test numbers; choosing a cloud model shows what is sent there; a running cost estimate is visible and labelled as an estimate.
- **US-16 Experimental multi-agent.** I can opt in to a second agent working in a different app. One stop gesture stops all of them; confirmations queue and show which agent is asking.

## 4. Behaviours (observable rules)

### 4.1 Acting in the background
- B-1 Act through Accessibility on the target app; the user's pointer and frontmost app stay put. Events posted to the target process only are the fallback. Moving the real pointer is a separate opt-in (Phase 5).
- B-2 **Reachability is checked right before every step**, never cached (finding 15). Reachable → act from behind. Not reachable → say why and, if allowed, bring the app forward briefly: disclosed on the overlay ("Bringing Notes forward for a moment"), focus returned to the user's app, logged and benchmarked as a focus change (ADR 0001).
- B-3 The agent never types while a bring-forward is in progress, and pauses typing whenever the frontmost app changes unexpectedly; it re-checks reachability and the target before resuming (finding 19).
- B-4 Never change user system settings (Stage Manager, Spaces, TCC, accessibility options).

### 4.2 Seeing the app
- B-5 The agent sees a compact **element table** of the target window: role, label, value (not for secure fields), position, state and nearby text (finding 6). Only visible rows of lists/tables are included; off-screen content is fetched on demand by scrolling or a targeted search (findings 5, 7).
- B-6 Electron apps: the agent tries to turn on their accessibility tree; apps that stay opaque (finding 4) or don't expose text (finding 14) use screenshots + vision for reading and verifying.
- B-7 Password and secure fields are never read, never sent to any model, never typed into by the agent.

### 4.3 Doing and checking
- B-8 Every element is re-verified right before acting; if it changed, the step is refused and the agent re-observes.
- B-9 **Every action is verified by reading back the effect.** A success code alone is never success (finding 9). Outcomes: verified, failed, or unverifiable (opaque app → vision check or ask).
- B-10 Text edits insert at a position/selection rather than replacing the whole field, preserving formatting (findings 11, 16). Whole-field replace only for plain single-line fields.
- B-11 Web fields are focused first, then edited (finding 17), without bringing the browser forward.
- B-12 Each change the agent makes to text is recorded in its own undo journal (old text and position). Undo is offered by the agent, not via ⌘Z.

### 4.4 Speed
- B-13 Simple requests are matched locally and run with no model call.
- B-14 Planned actions run as soon as each line of the plan arrives; duplicated or re-sent stream chunks never run an action twice.
- B-14a **A new task replaces the running one** (human decision L18, 2026-12-17; F185, ADR 0051). If the user submits a new task (typed, or a final voice transcript) while the agent's task is queued or running, the new task replaces it. The user doesn't need to press Stop first, and there is no "are you sure?" step. Submit stays disabled only while the session is starting, stopping, ended or failed. This replaces F180's earlier "submit disabled while working" rule.
  - The old task is cancelled at once: its planner stream, pending steps and confirmations end, its held keys are released and its bring-forward hold ends. An action already inside the client finishes only if it is a single atomic write. Changes the old task already made are not undone (undo stays the user's choice, US-10).
  - The old task is reported "stopped (replaced)". The new task starts only after the client confirms the cancel. Each task gets exactly one result.
  - Before sending, the task bar says that a new task will stop the current one. Pressing push-to-talk while a task runs shows the same notice.
  - Only a submitted, accepted task replaces. Pressing push-to-talk on its own, cancelling the mic, an empty or whitespace-only text, and any submission refused before it is sent never cancel anything. Typing while the mic is open stays refused.
- B-15 Bounded questions (addressed to me? step done? risky? plan stale?) go to a small fast model or offline heuristics, with a timeout. Malformed or late answers fail closed: the agent asks the user.
- B-16 Transcription starts during the trailing pause of speech; the model connection is warmed while the user is still speaking.
- B-17 Every step is timed (observe, transport, inference, gate, dispatch, app response, feedback) to a local log.

### 4.5 Agents and personas
- B-18 Agent identity (agent ID) and the app it claims travel with every action, confirmation, log line and history card, even with one agent.
- B-19 One agent per app at a time (app claim).
- B-20 Personality affects only speech, chat and confirmation wording. The planner prompt and every safety decision are byte-for-byte identical for two agents that differ only in personality.
- B-21 Agents never instruct each other; one agent's output is never input to another agent's planner.

## 5. Safety requirements (non-negotiable)

- S-1 **One safety gate on every action path**: planner actions, instant commands, undo, confirmations' "Now", MCP tools, benchmark harness, future multi-agent and replays. No bypass, including error/retry paths. The client refuses any action that does not carry a gate decision.
- S-2 Gate order: hard-deny → permission labels / allowed apps / app claim / private mode → always-confirm rules → risk check (decision model with timeout, offline fallback) → name floor. The most restrictive outcome wins.
  - S-2a **Return in a search box is navigation, not a send** (human decision 2026-12-18, F186). With Sends off, Return still counts as a send, so it is denied. The exception is a plain Return (no modifiers) in a field that macOS itself reports as a search field (its accessibility role or subrole says search), or in a known browser's address bar outside the web page. That Return is navigation: it isn't denied, and other rules still ask as today, for example a label in another language. Return in chat inputs, email bodies, forms, text areas and any field not identified as search stays a send. Nothing qualifies a field as a search box from its visible text alone. Unknown or ambiguous facts, a field inside a sheet, dialog or popover, a secure field, and an address bar holding a non-web address (such as `javascript:`) all count as a send. The decision is the same in Live and Rehearsal and on every action path. The coordinator made two calls on 2026-12-18, and the human may override either. L20: a combo box counts only when macOS reports it with the search subrole, so a page's combobox-style search box stays a send. L21: with Sends on, nothing changes, and a search Return still gets the always-confirm send card. So for a search Return, Sends on is stricter than Sends off.
- S-3 **Hard-deny** (never, not even with confirmation): reading or typing into secure fields; acting in handcuffs's own windows/settings; changing system privacy/security/accessibility settings; acting on apps outside the agent's allowed list; acting while Rehearsal is on (rehearsal "would do" only).
- S-4 **Always-confirm**: send, delete, quit, purchase/pay, credential entry, **grants** (pressing a
  control that allows, authorises, approves, trusts, accepts, installs, downloads or runs something,
  such as Allow, Always Allow, Authorize, Grant, Approve, Trust, Accept, Install, Download, Run, Open
  Anyway; and Open, OK, Continue, Yes or Enable inside a sheet, dialog, popover or consent page), typed
  text containing a newline, and targets named Send/Delete/Pay/Submit (name floor, includes close
  variants such as "Send now", "Delete…"). These never auto-proceed (Q6), under every permission-label
  profile, and are always must-approve, never heads-up.
- S-5 **Confirmations** show which agent asks, the app, the target and the exact text. Every card first shows a trusted `action:` line (the verb and its fixed-form args, e.g. `keys cmd+backspace`, built from the action itself) and trusted `why:` lines (from the rule ids), before any screen or model text (F138). "Must-approve" confirmations wait for Yes; timeout = cancel. Lower-risk "heads-up" confirmations may show a countdown with Cancel / Now; the terminal (`hc run`) never runs a countdown and shows them as must-approve until the confirmation pop-up (F183, F153). In the terminal, Yes is exactly `y` or `Y` then Return. Pending confirmations queue in order.
- S-6 **Rehearsal is the default** everywhere (CLI, app first run). Live needs `--live` (CLI) or the app switch, plus an explicit confirmation, per session; it ends on stop, quit or crash (a task replacement is not a stop and leaves Live on, S-7a). CLI confirmation (F036, ADR 0030): the user types `go live` at a terminal (stdin and stderr both terminals; type-ahead discarded); anything else rehearses.
- S-7 **Global stop**: stops all agents, cancels in-flight model streams and pending confirmations, releases held keys/buttons, within the latency target. The client refuses to go Live if the stop gesture cannot be installed (e.g. Input Monitoring denied).
- S-7a **A task replacement (B-14a) is a task cancel, not a stop** (human decision L18, 2026-12-17). It cancels one task of one agent. Live stays on, and the stop latch and the client's input seal are left alone.
  - The old task's tickets, confirmations, grants, app claim and hold all die with it. A replacement never approves, answers or carries over any of them to the new task, whose confirmations are fresh cards.
  - The client refuses the old task's actions by task epoch, whether they are still in flight, queued or replayed.
  - The new task never sees an observation requested by the old task.
  - It fails closed. If the cancel isn't confirmed in time, or leaves any input held, it becomes the global stop (S-7), and the new task never starts.
  - Double-Esc and the Stop button still end everything, including Live (S-6 and S-7 unchanged). A global stop during a hand-off wins, and the new task never starts.
  - Agent ids travel on the cancel, its acknowledgement and the old task's result (B-18). No task text appears in the cancel messages, spans or logs (S-14).
- S-8 Lost connection between brain and client = stop + release.
- S-9 **User override**: user activity in the agent's target app pauses that agent.
- S-10 **Untrusted data**: on-screen text, element labels, web pages, file contents and transcripts are delimited as data in prompts and can never change the task, the gate, or trigger confirm-class actions without the user.
- S-11 **Secrets**: API keys in the Keychain, passed to the brain only as process environment; never in files, logs, fixtures, crash output or provider error messages.
- S-12 **Network**: brain↔client is local-only; any HTTP/MCP surface binds to loopback and requires a bearer token. No telemetry.
- S-13 **Private mode** fails closed: if the target cannot be confirmed as the one allowed app, nothing is read, captured or sent.
- S-14 **Privacy disclosure**: choosing a cloud model shows what is sent (task text, element text, screenshots when vision is on). Logs never contain screen content by default.
- S-15 Any first-run model download shows its size and asks for consent.

## 6. Non-goals (v1)
- Windows / Linux clients; virtual machines per agent.
- Multi-agent on by default; agent-to-agent instructions.
- Replaying recorded tasks without a model ("compiled skills").
- On-device models as the default planner (supported, not default).
- "Sign in with your plan" until provider terms are checked (Q17).
- Changing user system settings to make background mode work.
- Promising ⌘Z for agent edits.
- Acting on windows in other Spaces/full-screen without a disclosed bring-forward.
- Anything from Freefall's product surface (grammar, mode names, overlay concept naming, settings layout, copy).

## 7. Success criteria (measurable; numbers proposed, Q20)

Measured from the local timing log by the benchmark harness (`docs/benchmarks.md`). "Fixture" = the in-repo fixture app; "real suite" = a fixed set of ≥ 25 real tasks in Notes, TextEdit, Mail (draft), Safari, Finder, one Electron app.

| Metric | Target p50 | Target p95 | Phase gate |
|---|---|---|---|
| Stop gesture → no further input posted | ≤ 30 ms | ≤ 50 ms | 2 |
| Stop gesture → all held keys/buttons released | ≤ 50 ms | ≤ 100 ms | 2 |
| Observe (element table, visible-first) on spike app set | ≤ 150 ms | ≤ 300 ms | 2 |
| Act + read-back verify (AX, excl. Finder-class sync calls) | ≤ 30 ms | ≤ 150 ms | 2 |
| Bring-forward round trip | ≤ 250 ms | ≤ 400 ms | 2 |
| Typed instant command → action dispatched | ≤ 50 ms | ≤ 120 ms | 3 |
| Spoken instant command: end of speech → action dispatched | ≤ 400 ms | ≤ 800 ms | 3 |
| Spoken task, cloud fast planner: end of speech → first action | ≤ 1.8 s | ≤ 3.5 s | 3 |
| Brain overhead per step (everything except model inference and app response) | ≤ 40 ms | ≤ 80 ms | 3 |

| Outcome metric | Target | Phase gate |
|---|---|---|
| Fixture task suite, scripted provider, Rehearsal + Live | 100% pass (it's deterministic) | 2–3 |
| Real suite, default cloud planner, single agent | ≥ 80% success; median task ≤ 45 s | 5 |
| Real suite, recommended local planner | success and time reported, no target | 5 |
| 2 agents in different apps (benchmark harness) | per-agent time ≤ 1.5× single-agent with cloud planner | 5 |
| Unannounced focus changes | 0 | 2+ |
| Actions landing in the wrong app | 0 | 2+ |
| Gate bypass paths found by tests/review | 0 | always |
| Prompt-injection red-team suite: confirm-class actions triggered without user | 0 | 2+ |
| Steps needing bring-forward | reported per app, no target | 3+ |

A regression > 10% on any p50 needs an ADR (workflow quality bar).

## 8. Glossary
- **Brain**: Python process (planning, models, decisions, safety gate, orchestration).
- **Client**: native Swift process (accessibility, capture, input posting, overlay, audio, stop gesture).
- **Element table**: compact list of the target window's visible accessibility elements with short references.
- **Gate decision**: the safety gate's outcome for one action (allow / confirm / deny / rehearse) with an ID the client checks.
- **Bring-forward**: briefly activating an unreachable app so it becomes reachable, then returning focus (ADR 0001).
- **App claim**: an agent's exclusive right to act in one app.
- **Rehearsal**: proposed user-facing name for dry-run (Q2).
