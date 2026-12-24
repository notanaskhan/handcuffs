# Real-time autonomy: target architecture

Status: human direction, 2026-12-24, as refined in discussion and by docs/general-agent.md (which wins on
conflicts: no wake word ever; uniform no-popup safety; payment completed by the human; browser route decided
by the trial in general-agent.md § 4). Summary of the human's architecture brief.

## Root causes today
1. Web pages are seen through a thin layer (macOS Accessibility on Chrome: empty URL reads, deep buttons not
   found); screenshots alone are slow and need the screen in front.
2. Safety rules depended on fragile signals (the AI-tool exemption relied on an AX URL read).
3. Every step waits on a model (post-action screenshot + "is it done?", 3–6 s).
4. Voice is half-duplex (wake-word rule, muting during speech, "running" during verification).
5. Atlas's own UI interferes (clicks on its card counted as user takeover; overlays over click targets).

## Layers
Mic → streaming STT (partials, semantic end of turn) → intent router → task manager (queue, merge, cancel)
→ planner (frontier model, low effort) choosing a route per step: integration / deep link or shortcut /
structure (web page elements or AX) / pixels → event-driven verifier → policy gate → act. A speculative planner
drafts while the user speaks and pre-executes only side-effect-free steps (open app, tab, page).

## Routes
- **Browser:** to be decided by the trial (fuller Chrome AX, AppleScript, extension with content-script reads
  and debugger-only-while-acting, or an own-profile Chrome over a debugging pipe). Only our app may use the
  link; every action goes through the gate. Chromium browsers get the fast path; Safari/Firefox fall back.
- **Native:** AX where strong (menus, fields, buttons, windows), app launching, AppleScript where offered,
  keyboard shortcuts; AX failures fall through to pixels.
- **Pixels:** the computer-use tool (screenshot → coordinates → real input), the universal fallback; owns the
  screen while active, the user's input wins.
- **Hints:** deep links and shortcuts in a data file; the general route must work without them.

## Real-time techniques
- Streaming STT with semantic end of turn; cloud option (evaluate Deepgram, AssemblyAI) plus on-device.
- Speculative planning on stable partials; never pre-execute sends, deletes, purchases or typing.
- Fast/slow split (Agent S2): planner plans; deterministic execution of planned steps back to back; a fast
  model for routine decisions; action chunking, stop at the first failure.
- Event-driven verification (URL changed, load complete, element present, field contains text, window in
  front); model only when ambiguous.
- Full duplex: mic open while acting; barge-in stops Atlas's speech; follow-ups merge, new tasks queue,
  "stop"/"instead" replace. No separate reasoning window.
- Workflow memory (Agent Workflow Memory): local, typed text blanked; replay still goes through the gate.

## Safety (refined; general-agent.md § 7 is authoritative)
Act immediately for non-send/spend/delete actions. Sends run when the user's words asked for the send and named
the recipient or the open conversation, with the app's own undo or an honest "Sending in 3… say cancel"; ask by
voice when the send or recipient came from the screen, a name is ambiguous, or > 5 recipients. Deletes to Trash
with undo; > 10 items need a spoken yes. Payment: go to the pay step, the human completes it. Hard denies stay.

## References
Speculative Actions (arxiv 2510.04371); Agent S2 (2504.00906); Agent Workflow Memory (2409.07429); Fara-7B
(2511.19663); Building Browser Agents (2511.19477); RedTeamCUA (2505.21936); WASP (2504.18575); Phoenix-VAD
(2509.20410); Claude computer use tool docs; Chrome DevTools Protocol, chrome.debugger, Native Messaging docs.
