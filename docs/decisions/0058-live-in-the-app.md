# 0058 — Live in the app: a fresh Live tree per click

**Status:** proposed (F120, 2026-12-21). Contract: docs/sprints/F120.md (Rev 1 after one evaluator round). Builds on
ADR 0030 (one Live period per client process), ADR 0032 (one session tree at a time), ADR 0036 (task bar),
ADR 0051 (task fence), ADR 0053 (confirmation pop-up), ADR 0055 (smooth by default). (0057 was taken by F106.)

**Context.** Spec S-6 (2026-12-20): in the menu-bar app one click on the Live switch turns Live on (the first time
behind one explanation); Live lasts until quit, stop, crash or permission loss; every launch is Rehearsal; only a
real mouse-up in our own panel that no handcuffs process posted can set Live, never the app channel, a keyboard,
menu, URL scheme, AppleScript, AX press or stored preference. Until F120, app trees were Rehearsal only
(`Tree.live()` returned False, `Tree.act_sender()` None: F153's seams).

## Decision

**Live comes from the spawn, never the channel.**
- A Live period is one **Live tree**. The switch's gated click gives the app a `LiveGrant`; `SessionHost.goLive`
  stops the ready Rehearsal tree and the next spawn carries `HC_APP_LIVE=1`. The grant is consumed by that one
  spawn and cleared by every Stop, Quit, retry, crash, back-off or missing brain, so every other path spawns
  Rehearsal. Nothing persists it; the only stored fact is "explanation seen" (`HCLiveExplanationSeen`).
- `hc session` pops `HC_APP_LIVE` with its descriptor variables (the client never inherits it); only exactly "1"
  is Live-capable. No app-channel message names or reaches Live state (guardrails G-L1/G-L2, G-C6 as replaced).
- A Live-capable tree arms once after the client's hello with F036's own path (`LiveRun.install`, `arm_live`: tap
  refusal, `ArmExchange`, stop re-check, `LiveState.begin`, an immediate tap check). No typed phrase: the click
  is the confirmation. The CLI keeps `--live` plus `go live` (ADR 0030 unchanged).
- A refused arm reports `state.live_block` and ends `ended{live_refused}`; the app respawns Rehearsal (never a
  crash) and shows the reason as a note under the switch.
- Live ends with the tree: any stop (double-Esc, Stop, channel `stop`), `bye`, a lost client, permission loss
  (TapWatch with `live=tree.live`). A task replacement (F185) is a task cancel, so Live stays on.
- `Tree.live` / `Tree.act_sender` are the tree's `TreeLive` (`hc.cli.app_live`): one ActSender per Live tree
  (the link's outbox, the armed period's arm id, an in-memory undo journal, lines to the running task's feed).

**The click-source rule** (`HCAppCore.LiveClick`, the views in HCAppUI `LiveSwitchView`). Mouse-down and
mouse-up on the same control, the up inside it, single clicks, both events with `kCGEventSourceUnixProcessID`
(field 41) == 0, `kCGEventSourceStateID` (45) == `kCGEventSourceStateHIDSystemState` (1),
`kCGEventSourceUserData` (42) == 0, `kCGMouseEventSubtype` (7) == 0, and the tree `.ready`. Checked against the
macOS SDK 27.3 header CGEventTypes.h (lines 174, 352, 356, 368, 483; Apple's page
https://developer.apple.com/documentation/coregraphics/cgeventfield/eventsourceunixprocessid is JS-rendered).
The same facts as F153's card (ADR 0053). The views refuse first responder and the AX press, have no key
equivalent and accept the first mouse. The panel never becomes key. The menu item only opens the panel.

**The task bar never holds the keyboard while Live acts** (ADR 0036 hand-off). A Live submit (typed or voice)
hides the bar; while Live is working the hotkey and the menu show it passive (`orderFrontRegardless` without
`makeKey`, `canBecomeKey` false); a key bar is closed when Live starts working. Mid-run replacement in Live goes
through push-to-talk.

**Our own windows.** v1 has no coordinate click: `tap` is an AX press on an element of the target pid, keys go
`postToPid` to the target pid after the frontmost check (client row 11), and row 9 refuses every handcuffs
pid/bundle. So no act can land in the bar, the Live panel or F153's card by its frame; a client guardrail pins
that no act path builds a mouse event. A future coordinate click must add every handcuffs panel frame to the
self-window check.

**No input while a user key or button is down** (S-7, L26 assumption). Client row 9b, right after row 9 and
before every OS-reading row: wait in 20 ms steps (re-reading the latch and Live) while
`CGEventSourceKeyState(.hidSystemState, k)` (k < 128, Caps Lock excluded) or `CGEventSourceButtonState` says
down, up to 1000 ms, then `busy`; after a wait the expiry is judged again (CGEventSource.h, SDK 27.3).

**The tree-wide gen floor** (F185-SEC L2): one `GenFloor` per tree, so a late observation of an earlier task
never answers a later one (the real client's gens rise for its process life).

**Progress.** A Live tree's feed shows `acting` / `asking` (app channel 1.5) and counts act results: all verified
→ done, some failed → partial, none → failed/all_denied.

## Residual risks (stated, for the human and the security review)
- **Spawning `hc session` with `HC_APP_LIVE=1`.** Any local process can make a socketpair and a FIFO and run the
  brain Live-capable. That needs local code execution as the user, and the client still needs its own
  Accessibility and Input Monitoring (TCC goes to that process's responsible app); it is the same class as ADR
  0030's pty residual. No speed bump was added (a parent-path or ad-hoc signature check is bypassed by the same
  attacker). Open for the human.
- **Event-origin facts** are measured in batch B (L5). If a hardware click reports a non-zero pid, the rule needs a
  measured amendment (fails closed until then: Live can't be turned on).
- **F102 L3 (voice review before Live)** rests on the planner's L26 assumption plus row 9b; still open for the
  human (launch.md § 0).
- Respawn latency on each click (brain + client start, about a second): accepted.
