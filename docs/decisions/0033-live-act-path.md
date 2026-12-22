# 0033 — Live act path: ticket liveness binding, client check order, layout-aware keys, background launch

**Status:** accepted for the build (F049, 2026-12-17). Contract: docs/sprints/F049.md, Rev 1–3. Evaluator
approval and security review are still pending.

## Context

F049 is the first feature that posts real input. Before it, F036 armed Live but sent no `act`, and the dispatcher
minted tickets for `ready` acts that never left the brain. The F036 security review asked that tickets minted
before F049 never be accepted. The F052 review asked for single-use tickets with a short expiry. The F179 notes
asked for:

- a pre-act reach check before any EventSink call;
- a settled visibility read;
- a gen rule that doesn't refuse a confirmed act.

## Decisions

### Ticket liveness binding (protocol v1.3)

- **New fields.**
  - Every `act` body carries `arm_id`, the envelope id of the `arm` the client accepted, and `expires_ns`, which
    is mint time + 2 s in mach uptime (the `ts_ns` domain).
  - `bring_forward` carries the same two fields.
  - Both are written by `TicketIssuer.issue(…, binding=LiveBinding(arm_id, now_ns))` and covered by the MAC.
- **Binding checks.**
  - The binding is validated before any ledger record is consumed, so a bad binding never burns a decision.
  - A bring-forward ticket needs a decision with an act body.
- **Client checks.**
  - The client stores the accepted arm id once (`ArmTag`, a set-once Mutex, written before `tryArm()` and
    never overwritten).
  - It refuses an act whose `arm_id` differs (`bad_ticket`).
  - It refuses an act past `expires_ns`, or one more than 2 s in the future (`expired`).
  - It remembers each `action_id` per Live period and message type (`ReplayWindow`, 1024 entries; expired
    entries are evicted, and a full window refuses with `busy`).
- **Effect on older tickets.** A ticket minted before v1.3 fails the closed schema, and lockstep refuses the old
  minor anyway.

### Brain send path

- **Outbox.** `BrainServer.send` writes an `act` only if `ActOutbox.take` finds the byte-identical act the
  dispatcher put there, and only once. The outbox is cleared on stop and on disconnect.
- **ActSender order.**
  1. Register the result future.
  2. Synchronously: the stop switch, then the brain-side expiry. Nothing is awaited between these and the
     write (AST guardrail).
  3. `send`.
  4. `acting:`.
  5. Wait for `act_result` for 4.5 s (TTL 2 s + launch wait 1.5 s + 1 s margin).
  6. One fixed result line.
- `ready:` is never printed.
- **Turn effect.** Anything other than `verified` ends the turn. A timeout says the helper "may have acted".

### Client check order

- **The ladder.** First failure wins (contract § 2.1, Rev 2 V14):
  1. stopped
  2. not armed
  3. ticket MAC; `live`; `args.bundle_id == app.bundle_id` for launch
  4. arm id
  5. expiry
  6. replay
  7. bring-forward in progress
  8. Private mode
  9. own app (launch ends here)
  10. the pid was observed this step (identity and launch date are checked by F179's `PreActReach` in 12)
  11. frontmost unchanged; unknown counts as changed
  12. F179's `PreActReach` (the one stage rule) plus a settled read
  13. gen not newer than any gen the client issued (an older gen is fine)
  14. target unique by fingerprint, never by ref
  15. secure
  16. focus owner and judged fingerprint
  17. keys: parse, system combo, layout
- **Re-reads.** After every OS-reading check the client reads the latch again, then `isLive`.
- **Executors.** They take a `Passed` value that only the ladder can make. Each effect sits behind an effect gate
  (latch, Live, expiry).
- **Settled read.** If the target's on-screen layer-0 window bounds equal those recorded at the step's
  observation, the window has been at rest. Otherwise a second read 50 ms later must show the same bounds. A
  forged AX frame that matches an animation frame therefore can't make the window read as reachable.
- **Focus.** The focus is checked again before every key down: the same element and the same owner pid, or
  still none.
  - A null `focus_fp` allows only a cmd/ctrl combo whose focused element is not a text-entry role.
  - `insert` always needs a judged focus that is the target itself.

### Keys

- **Layout-aware mapping.** A character key's keycode is the one keycode that types it on the current layout,
  with no modifiers **and** under the combo's own modifiers (`UCKeyTranslate` `modifierKeyState`). If they
  disagree, or the key is missing or ambiguous, or there is no Unicode layout data or ASCII-capable layout,
  the act is `unsupported`. This matters because on AZERTY the ANSI keycode for `a` types `q`, so an ANSI table
  would turn `cmd+a` into cmd+q.
- **Named keys** (return, esc, arrows, F-keys) use fixed `kVK_*` codes on any layout.
- **Main thread.** TIS is read on the main queue with a 100 ms bound. The SDK header states no thread rule, so
  this is the conservative choice; a timeout reads as no layout.
- **System combos** are refused with `wrong_app` by superset match. `cmd+q` and `cmd+w` stay allowed at the
  client; the gate's confirm rules cover them.
- **Planner Esc.** Two planner Esc presses within 1 s may trip the double-Esc stop if postToPid events reach
  the session tap. This is accepted as a safe-side denial of service. Batch B measures it.

### Typing (Slice 1)

*Superseded for `insert` by ADR 0041 (F058: range insert at end, start or selection, byte-exact read-back).*

`insert at:"selection"` checks, in order:
1. the target is an editable role, is focused, and has an empty selection;
2. `kAXSelectedText` is settable;
3. the effect gate;
4. one `kAXSelectedText` write;
5. a read-back: the value grew by exactly the text and contains it.

Keys are never posted as a fallback. Range insert, replace and web fields stay with F058–F060.

### Launch

`launch` resolves the app with `urlForApplication(withBundleIdentifier:)`, then requires both of these:
- **Location:** the resolved, symlink-free path is under `/Applications/`, `/System/Applications/` or
  `/System/Library/CoreServices/`. A same-bundle copy in ~/Downloads is never opened.
- **Signature:** `SecStaticCodeCheckValidity` with `kSecCSBasicValidateOnly` against
  `identifier "<id>" and anchor apple generic`.
  - Basic validation skips resource and page hashing, so Chrome checks fast.
  - The kernel and Gatekeeper still check the executable that actually runs.
  - Batch B times it; the target is p50 < 100 ms.

How "running" is read:
- From the kernel: `proc_listallpids` + `proc_pidpath` inside `Contents/MacOS/`.
- Never from NSWorkspace's list, which goes stale without a run loop.

How the app is opened:
- `openApplication(at:configuration:)` with `activates = false` and `addsToRecentItems = false`.
- An app may still activate itself when it starts; `activates` only controls what NSWorkspace does.

Results and the harness:
- A stop during the 1.5 s wait answers `unverifiable`.
- No launch override exists in this slice (security review MEDIUM): `HC_LAUNCH_TEST_ROOT` and `HC_LIVE_HARNESS`
  appear nowhere in app/Sources (guardrail). The batch B harness brings them back together with a client that
  announces `test_harness`; production brains already refuse that capability (`hello_err test_client`).

### Sleep

Expiry uses uptime, which stops while the Mac sleeps. `SleepGap` compares uptime with `CLOCK_MONOTONIC_RAW`
(which keeps counting during sleep) from the moment of arming. Growth over 500 ms ends Live
(`StopReason.sleep`), checked at every act. The brain still ends the session on a heartbeat gap of more than 1 s.

## Sources checked (2026-12-17, macOS 27.3 SDK headers on this machine; links for the human to re-check)

- **Security, `SecStaticCode.h`** (27.3 SDK):
  - `kSecCSDoNotValidateResources = 1 << 2`;
  - `kSecCSBasicValidateOnly = kSecCSDoNotValidateExecutable | kSecCSDoNotValidateResources`.
  - https://developer.apple.com/documentation/security/secstaticcodecheckvalidity(_:_:_:) ·
    https://developer.apple.com/documentation/security/seccsflags
- **AppKit, `NSWorkspace.h`** (27.3 SDK), `NSWorkspaceOpenConfiguration`:
  - `addsToRecentItems`: "Add the application instance or documents to the Recent Items menu. Defaults to YES";
  - `activates`: "Bring the application instance to the foreground. Defaults to YES".
  - https://developer.apple.com/documentation/appkit/nsworkspace/openapplication(at:configuration:completionhandler:)
  - https://developer.apple.com/documentation/appkit/nsworkspace/urlforapplication(withbundleidentifier:)
- **HIToolbox `TextInputSources.h` and CarbonCore `UnicodeUtilities.h`** (27.3 SDK):
  - `TISCopyCurrentKeyboardLayoutInputSource`, `kTISPropertyUnicodeKeyLayoutData`,
    `kTISPropertyInputSourceIsASCIICapable`, `UCKeyTranslate`, `kUCKeyTranslateNoDeadKeysBit`.
  - https://developer.apple.com/documentation/coreservices/1390584-uckeytranslate
- **HIServices `AXUIElement.h` / `AXAttributeConstants.h`:**
  - `kAXFocusedUIElementAttribute`, `kAXSelectedTextAttribute`, `kAXSelectedTextRangeAttribute`,
    `AXUIElementIsAttributeSettable`, `AXUIElementGetPid`, `AXUIElementSetAttributeValue`,
    `AXUIElementSetMessagingTimeout` (per element, never the system-wide element).
  - https://developer.apple.com/documentation/applicationservices/axuielement_h
- **Kernel:**
  - `proc_listallpids` / `proc_pidpath` (`<libproc.h>`);
  - `clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW | CLOCK_UPTIME_RAW)` (`<time.h>`, man clock_gettime(3)).

No new dependency: Security, AppKit, Carbon.HIToolbox, ApplicationServices and libproc are system frameworks.

## Residuals (for the security review)

- **Basic signature validation:** a bundle whose resources were changed after signing still passes.
- **Settled read:** a hostile app that keeps a real, visible, full-size window at rest on stage reads reachable.
  That window is genuinely visible to the user (ADR 0031).
- **Launch:** an app may activate itself.
- **Esc:** planner Esc may trip the stop (safe side).
- **Not built yet:** the live harness (tools/live_harness) and the `hc-reach-check launch-trust` tool are needed
  only for batch B and are not built in this slice. No launch override or harness flag exists in app/Sources
  (guardrail); the brain already refuses a `test_harness` client, and no build path may use the harness flag or
  `.build-harness` (W1 (d) scan, which fails on an unreadable file).
- **Bring-forward:** it stays fail closed (`not_armed` / `bad_ticket`) until F053 wires it. Its replay and
  liveness checks therefore move to F053.

## Security review delta (2026-12-17)

- MEDIUM fixed: the harness launch override is removed from this slice (see Launch).
- LOWs folded in: insert acts only on `AXTextField`/`AXTextArea`/`AXSearchField`/`AXComboBox`; a timed-out
  `kAXSelectedText` write answers `unverifiable`; a failed key down also gets its up; the effect gate checks
  the sleep gap; Secure Event Input is checked before every key down and before the AX write; the held ledger
  refuses downs once Live ended; the layout is re-read right before the first key down; `f11`, `ctrl+1`…`9` and
  `cmd+shift+6` are system combos; `end_turn` clears the act outbox.
- Backlogged by the coordinator: launch signature residuals; a focus re-check before every modifier down.

## Evaluator delta (2026-12-17)

- The launch signature check runs under a 500 ms budget (`Budget.run`); past it the act is `failed/timeout`
  and nothing is opened. `activates` is never true (guardrail).
- The sleep gap is also read at every client heartbeat (`ActPath.heartbeat()` in ClientApp's `tap`).
- Clock domain: `hc-clock-check` prints the client's uptime; a contract test checks it lies between two
  `time.monotonic_ns()` reads around the spawn.

## Update 2026-12-18 (F053, ADR 0037)
The bring-forward handler no longer fails closed. Its ladder: sleep gap, stopped, Live, MAC, arm id, expiry,
its own replay window, the shared focus lease (an act and a bring step are never in flight together), Private
mode (`private_mode`), own app, Secure Event Input, a latch/Live re-read, then the engine. Ticket rule tightened:
a focus decision mints only a `bring_forward` ticket, any other decision only an `act` ticket.

## Update 2026-12-18 (F061, ADR 0047)
Keys: once the key down went out, a stop, a disarm or a sealed down answers `unverifiable` with `act_us`, never
`refused`. A refusal before the key went out is unchanged. The brain treats a keys `verified` as "sent, not
checked" (no read-back exists) and a keys `refused` as "may have changed".

## Update 2026-12-22 (music-fixes, human direction)
A `launch` act now opens with `NSWorkspace.OpenConfiguration.activates = true`, and a launch of an app that is
already running opens it again (same gate first) so it comes to the front: the human said "open Music" and
Music opened behind their window. The agent's "ask before bringing apps forward" toggle now asks for a launch
too (hc.safety.focus_change). Launch trust (location + Apple-anchored signature) and the brain's launch rules
are unchanged. Doc: https://developer.apple.com/documentation/appkit/nsworkspace/openconfiguration/activates
(default true: "brings the app to the foreground").

## Update 2026-12-22 (launch-live, human's Mac)
"Is the app running?" was "some kernel executable path lies inside `<bundle>/Contents/MacOS/`". Google Chrome
runs its main executable from a code-sign clone (`/private/var/folders/…/X/com.google.Chrome.code_sign_clone/
…/Google Chrome.app.bundle/Contents/MacOS/Google Chrome`), so a running Chrome was never seen and every launch
of it timed out after 1.5 s. Now (`RunningCheck`) a process outside the bundle also counts when its executable
is the bundle's own `CFBundleExecutable` directly inside a `Contents/MacOS/` folder and its running code
(`SecCodeCopyGuestWithAttributes` by pid, then `SecCodeCheckValidity` with default flags; basic-only flags are
rejected for a dynamic guest, -67070) meets `identifier "<id>" and anchor apple generic and certificate
leaf[subject.OU] = "<the trusted bundle's own Team ID>"` (`anchor apple` for Apple's apps, which have none).
It only decides whether a launch already has its app; what is opened is still the trusted bundle URL behind
the same gate. Measured on the human's Mac: Chrome seen in ~28 ms, wrong bundle id refused.
https://developer.apple.com/documentation/security/seccodecopyguestwithattributes(_:_:_:_:)
https://developer.apple.com/documentation/security/seccodecheckvalidity(_:_:_:)
