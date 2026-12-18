# 0040 — AX press and read-back verification

**Status:** accepted for the build (F057, 2026-12-18). Contract: docs/sprints/F057.md, Rev 1 + Rev 2 (§ 14,
approved) and the build notes in § 14.11. Evaluator approval and security review are still pending.

## Context

Since F049, `tap` has reached the client as `{op: "press"}` with the judged target `{ref, fingerprint}`, and
answered `failed/unsupported`. Spec B-9 requires every action to be verified by reading back its effect: "a
success code alone is never success". The spike (docs/spikes/background.md, finding 8) showed that background
`AXPress` works without stealing focus, takes 0.1–5 ms (Finder ~100 ms), and that apps can return success
without doing anything (FixtureApp `--lying-set` reproduces this).

## Decisions

### The press

- **Target.** Only the node ladder row 14 re-verified: a fresh `ActWalk.rows` walk, exactly one fingerprint
  match, never matched by ref (ADR 0038).
- **Roles.**
  - Allowed: `AXButton`, `AXCheckBox`, `AXRadioButton`, `AXLink` and `AXDisclosureTriangle`.
  - Not pressed (`failed/unsupported`):
    - text-entry roles;
    - pop-ups, menu buttons and menu items (they open transient menus; pick's job);
    - rows, cells and unknown roles;
    - the window controls `AXCloseButton`, `AXFullScreenButton`, `AXZoomButton` and `AXMinimizeButton`
      (coordinator decision). This is checked on the S0 subrole, because walk rows carry no subrole.
- **Pre-press checks (P1–P8)** run on a fresh snapshot S0. First failure wins, and a stop or disarm that landed
  meanwhile wins over every one of them:
  - the owner pid is not the act's pid → `wrong_app`;
  - the target vanished, or its role changed since the walk → `stale`;
  - the role can't be read → `ax_error`;
  - the subrole can't be read, or it is secure → `secure_field` (fail closed);
  - enabled or the action names can't be read → `ax_error`;
  - disabled, a non-bool or missing `AXEnabled`, or no `AXPress` among the actions → `unsupported`.
- **Timeouts.** The press runs with a 0.5 s messaging timeout. It is set before the Live re-read, so nothing can
  block between the effect gate and the press. The timeout goes back to 0.15 s right after the press.
- **One call, never retried.** There is exactly one `AXUIElementPerformAction(target, kAXPressAction)`. Apple
  says `kAXErrorCannotComplete` "does not necessarily mean that the function has failed" and that a client "can
  try to call this function again"; we never do, because a retry could press twice. How each return code is
  answered:

  | Return | Answer |
  |---|---|
  | `success` | the read-back decides |
  | `cannotComplete` | the read-back decides, but no change gives `unverifiable`, never `no_effect` |
  | `actionUnsupported` / `notImplemented` | `failed/unsupported` |
  | `invalidUIElement` | `refused/stale` (nothing was pressed; F050 re-plans) |
  | anything else | `failed/ax_error` |

- **No other input path.** There is no coordinate click, key, mouse event or AX write in the press path
  (guardrails G-P1, G-P2).

### The read-back

- **Snapshot.** At most 48 IPC calls within a 100 ms budget, with the stop flag and the budget checked before each
  call; the first timed-out call ends it. It reads:
  - **the target:** role, subrole, enabled, action names (S0 only), title, description, value, selected,
    expanded and child count;
  - **its window:** title and child count (a sheet adds a child);
  - **the app:** window count, and the focused window and focused element as handles compared with `CFEqual`;
  - **the 8 siblings nearest the target (10 before security LOW-2/LOW-3):** role, subrole, and the text (a static text's value, otherwise the
    title).
  - **Neighbour limits.** The parent's children are copied up to 65. If the target isn't among the first 64,
    no siblings are read and the snapshot is capped. More than 8 siblings also marks it capped.
- **Values.** They are read only when `ReadBack.mayReadValue` allows it: a check box, radio button, disclosure
  triangle, static text or slider whose subrole is known and not secure. Never from a text-entry, secure or
  unknown-role element, which keeps typed text and secrets out (guardrail `readBackValueReadsAreGatedByMayReadValue`).
- **Compare.** A field counts as changed only when both sides are known (a value, or a definite "none"):
  - an unknown side only makes the result incomplete;
  - focus moving onto the target itself never counts;
  - "target gone" counts, and is set only by `invalidUIElement` after the press.
- **Schedule.** S1 is read at once, S2 at 8 ms and S3 at 55 ms after the press. Any change gives `verified`. A
  `success` press with S1–S3 all complete and unchanged gives `failed/no_effect`. Anything else gives
  `unverifiable`. A stop after the press answers `unverifiable`.
- **Privacy.** Nothing read leaves the snapshot: `readback` and `ax_error` stay null on the wire, and nothing
  from it is logged (guardrail G-P5).

### Numbers

On the fake clock (200 µs per IPC call):
- the verified path is ≤ 30 ms (test T11);
- the no-change path is bounded separately at ≤ 70 ms (S3 at 55 ms plus one snapshot);
- the slow-call worst case is about 2 × (100 ms + one 0.15 s call) + 55 ms.

Batch B records the real p50 and p95 of act + verify for FixtureApp's Increment against spec § 7 (p50 ≤ 30 ms,
p95 ≤ 150 ms). Being over budget is a stated deviation here, never a silent pass.

## Guardrail changes (intentional)

- `SecureScanTests`:
  - the press read-back's value reads are checked by their own test;
  - `ReadBackReader.swift` is the second single attribute helper;
  - the test-support file list gains `FakeAXPress.swift` and `PressScene.swift`.
- `ActGuardrailTests`: `RealAXPressBackend(` is a G2 builder, and the new file joins the system-wide scan.
- HCAccess `GuardrailTests`: `RealAXPressBackend.swift` may import ApplicationServices.

## Sources checked (2026-12-18)

All from the macOS 27.3 SDK headers on this machine (HIServices `AXUIElement.h`, `AXActionConstants.h`,
`AXAttributeConstants.h`) and developer.apple.com.

- `AXUIElementPerformAction`: macOS 10.2+, not deprecated. Its discussion of `kAXErrorCannotComplete` is quoted
  above. https://developer.apple.com/documentation/applicationservices/1462091-axuielementperformaction
- `kAXPressAction` = `"AXPress"`: "Simulate clicking the UIElement, such as a button".
  https://developer.apple.com/documentation/applicationservices/kaxpressaction
- `AXUIElementCopyActionNames`, `AXUIElementGetPid`, `AXUIElementGetAttributeValueCount`,
  `AXUIElementCopyAttributeValues`, `AXUIElementSetMessagingTimeout`.
- `kAXEnabledAttribute` ("a disabled push button's kAXEnabledAttribute will be false"), `kAXParentAttribute`,
  `kAXWindowAttribute`, `kAXFocusedWindowAttribute`, `kAXFocusedUIElementAttribute`.
  https://developer.apple.com/documentation/applicationservices/axuielement_h

No new dependency.

## Residuals (for the security review)

- **An unrelated change can read as `verified`.** A label that changes on its own (a clock, a progress label)
  can make a no-op press look verified. The scope is limited to the target, its window, the app's windows and
  focus, and 8 siblings, and the brain's next step observes anyway. F061 owns the outcome model.
- **The label can change before the press.** P5 and P6 re-read role and subrole between the row-14 walk and the
  press, but not the label.
- **A press may activate the app.** The next act is then refused at row 11 (`focus_changed`).
- **A `cannotComplete` press may land after `unverifiable` was answered.**
- **`invalidUIElement` from the press call re-plans.** If the app performed the press and then tore the element
  down before replying, a re-plan may press again. It is mitigated by the fresh observe, the gate, confirm
  classes asking again, and F050's cap of two re-plans. F061/F067 own the retry policy (progress.md proposals).

## Update 2026-12-18 (F061, ADR 0047)
`invalidElement` from the press call now answers `unverifiable` (with `act_us`) instead of `refused/stale`, so F050's
automatic re-plan can't press an equivalent control again. The table row above and the last residual are
superseded by this. A target gone before the press (P-checks on S0) stays `refused/stale`.
