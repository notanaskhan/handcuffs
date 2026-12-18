# Contract addendum — F053 activation (batch B 2026-12-18: the bring-forward failed safely)

Branch `fix-f053-activation` from main 8a84644. Investigation only: no code yet, nothing run live.

## 1. What happened (batch B record, the timing log, the code path)

- **Setup:** Stage Manager on, FixtureApp in the strip (`off_stage evidence=0`), TextEdit in front. `hc run --live` was
  typed through a pty from Cursor's terminal.
- **Output:** the disclosure line, then `couldn't bring FixtureApp forward (unknown)`, exit 4. TextEdit stayed in
  front, no row was added, no modifiers were held.
- **Timing log** (`~/Library/Logs/handcuffs/timing-20261218.jsonl`; read-only): one span
  `{"span":"bring_forward","app":"dev.hcfixture.FixtureApp","outcome":"failed","focus_change":true,"ms":2059}`,
  right after the turn's observe (53 ms). There is no `bring_back` span, so no hold was ever stored.
- **What that maps to** (`BringForwardService.done`, pinned by `BringForwardServiceTests` "never"):
  - status `failed`, reason `null`, `return_us` 0 is exactly `.timedOut` with `targetFrontUs == nil`;
  - that means the activate call was made and accepted, but the target was never seen in front during the
    wait (800 ms stage cap plus the reads);
  - `focus_change` is true only because an activate call was made (F052's wire rule), not because anything moved.
- **The two lines on screen:**
  - `(unknown)` is the brain printing a `null` reason (`run_text.BF_REFUSED`): not a client code, a wording bug.
  - `hc-client: Live ended` is the client's stderr line from the run's normal end-of-run disarm. It interleaves with
    the brain's stdout; it is not the cause.
- **Offline repro:** the existing fakes already produce this exactly: `FakeActivator` returns `.plain` (accepted) and
  the frontmost never changes. The result is `failed`, `return_us` 0, and the "(unknown)" line. Nothing in our code
  rejected the bring.

## 2. Cause (most likely) and the Apple docs

The SDK 27.3 headers on this Mac:
- **`NSRunningApplication.h`:** `-activateWithOptions:` returns "`YES` if the request to activate was successfully
  *sent*", not that activation happened. `NSApplicationActivateIgnoringOtherApps` is "deprecated in macOS 14 and will
  have no effect".
- **`activateFromApplication:options:`** (macOS 14+): "The other application should call `-yieldActivationToApplication:`
  or equivalent prior to this request being sent."
- **`NSApplication.h` `-yieldActivationToApplication:`** "Explicitly allows another application to make itself active.
  Calling this method will not deactivate the current app, nor will it activate the other app."

The online docs (fetched 2026-12-18) say the same:
- https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(from:options:): "Calling this method
  doesn't guarantee app activation. For cooperative activation, the other application should call `yieldActivation(to:)`
  or equivalent prior to the target application invoking `activate()`."
- https://developer.apple.com/documentation/appkit/nsapplication/yieldactivation(to:)
- https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(options:)

So, since macOS 14, an activation request from a process that isn't the active app may be dropped, and nothing tells
the caller. `hc-client` is a plain tool (no NSApplication, no run loop) and can't yield anything. The active app
(TextEdit) didn't yield either.

**Why it worked before:**
- batch A probe: home was Cursor;
- F052 Rev 7: home was Cursor, 5/5;
- c7f96a2, run 1: home was Chrome, and it activated.

In all of those the command was typed by the human into Cursor's terminal just before the run. In this run the
command came through a pty while TextEdit was active.

**Hypotheses, to be told apart in § 4:**
- **H1 (likely):** the system weighs recent real user activity of the requester's responsible app (Cursor).
  Synthetic pty input, with another app active, gives it no claim.
- **H2:** fix-child-session's `start_new_session=True` changes how the system attributes the spawned client.
- **H3:** the target did come forward, but every frontmost read was unknown for the whole wait (ADR 0024 2b's
  abandoned-read case). Unlikely: the per-app `AXFrontmost` read of the target answers early (Rev 7 evidence), and
  TextEdit was still in front at the end.

## 3. Candidate fixes

| | Change | For | Against |
|---|---|---|---|
| **C0, always** | Honest outcome. A `failed` with no reason prints `macOS didn't bring FixtureApp forward; click FixtureApp once, then run again`. `return_us` is non-null only if the target was seen in front (or a restore activation ran), so `focus_change` and the counter stop counting non-events. | No new API; no false benchmark counts | An amendment to F052's wire rule (Rev 2 item 7) and to ADR 0037 § counting |
| **C1** | A new last ladder rung when the request doesn't land within 150 ms: `AXUIElementSetAttributeValue(appElement(target), kAXFrontmostAttribute, kCFBooleanTrue)`, the Accessibility grant we already hold. The same rung for restoring home. | We are an Accessibility client already; window tools use this attribute; no launch race | ADR 0024 bans `kAXFrontmostAttribute` writes, so this needs an ADR amendment and a human decision. The header doesn't say the attribute is writable. Unmeasured. |
| **C2** | `NSWorkspace.openApplication(at:configuration:)` with `activates = true`, for a running app only (exact pid and launch date checked first). | LaunchServices path; the spike measured `open -b` working | ADR 0024 bans it (it can launch an app that just quit). The docs don't promise it escapes cooperative activation. Slower. |
| **C3** | A documented limitation: the user clicks the app once, then the run continues (reach is ok, no bring needed). | Zero risk | The feature doesn't do its job |

**Recommendation:**
- C0 now, whatever else happens.
- C1 or C2 only after the § 4 probe shows that one of them lands where the plain rung doesn't (human decision; ADR
  0024 amendment).
- C3 is the fallback wording if neither lands.

## 4. Diagnostic probe for the next live sitting (human present, FixtureApp only, nothing else touched)

**Code changes first:** `hc-bring-check --live --probe` gains two forced rungs, probe-only and never used by the
engine: `ax_frontmost` (C1) and `workspace_open` (C2, running app only).

| # | Setup | Measures |
|---|---|---|
| D1 | FixtureApp in the strip, TextEdit clicked in front by the human; the probe started from Cursor's terminal by the human typing | plain / from_source / ax_frontmost / workspace_open, 3× each: landed? |
| D2 | As D1 but Cursor in front | the same; expected: plain lands (batch A) |
| D3 | As D1 but the probe started through a pty (no human keystrokes) | tells H1 apart |
| D4 | `hc run --live` as in batch B with C0 in place, plus a spawn without `start_new_session` (a debug env switch, test builds only) | tells H2 apart |

D1–D3 also record the per-app `AXFrontmost` of the target and of home at every poll (the existing `--trace`), which
settles H3.

## 5. Tests to write first (offline, fakes)

- **Brain:** `failed` with no reason prints the C0 line; no "(unknown)".
- **Client:** an accepted activation that never lands gives `failed` with `return_us` null (C0). An accepted activation
  that lands keeps `return_us` 0, meaning "activated, not restored".
- **Probe:** `ActivationProbe` forces each new rung on its own; the engine's ladder is unchanged until a decision.
- **Guardrails:**
  - `kAXFrontmostAttribute` writes stay banned outside the probe-only rung file (C1 not adopted yet);
  - `NSWorkspace.openApplication` appears only in `LaunchTrust` (F049) and the probe rung.

## 6. Not decided here

Adopting C1 or C2 in the engine (ADR 0024 amendment, human), and any change to the F053 hold semantics.

## 7. Update 2026-12-18: D3 and D4 results, and D5

**Results.**
- **D3** (`hc-bring-check` through a pty, TextEdit in front): plain, ax_frontmost and workspace_open all landed
  3/3; from_source did not. `--runs 3 --trace` came out ok.
- **D4** (`hc run --live`, same setup): failed, with `focus_change: true`.

**What D4's focus_change says.** Under C0, a `failed` bring with `return_us` set comes from only one of these:
- the target was seen in front;
- a restore activation ran (`restored` or `failed`).

Given that TextEdit stayed in front, the likely path is the engine's Rev 7 rule: "an unknown front never stops
the restore". With every frontmost read unknown, it activates home, can't confirm it, and reports
`failed(home_not_restored)`. So in hc-client the frontmost reads may be failing (H3 inside the client), and that
hides whether the target ever came forward.

**Differences between hc-bring-check (works) and hc-client (fails):**

| | hc-bring-check (D3) | hc-client (D4) |
|---|---|---|
| thread | main thread, top-level code | `handcuffs.bring` GCD queue; main parked in `dispatchMain()` |
| session | `script`'s session, a controlling tty | its own session (`start_new_session=True`), no ctty, stdin /dev/null |
| environment | the shell's (`__CFBundleIdentifier`, `XPC_SERVICE_NAME`, …) | `CLIENT_ENV_KEEP` only, plus `HC_*` |
| before the bring | nothing | an observe walk, the stop tap (listen-only CGEventTap) and other AX readers in the same process |
| identity | the same unsigned debug build directory, no Info.plist | the same |
| ladder | the same `RealActivator` (plain first) | the same |

**Built for D5:**
1. **Client:** one `bring_forward` line per engine run in `~/Library/Logs/handcuffs/client-events.jsonl`, with
   codes and numbers only:
   - outcome, rung, activate / target-front / reach / return / total µs, and restore;
   - per-source read counts: per-app target and home yes/no/unknown, and the system-wide target/home/other/unknown.
2. **Tool:** `hc-bring-check --live --runs N [--trace] --queue` runs the engine the way hc-client does (a background
   queue, main parked in `dispatchMain()`). Every run prints the same read counts and the thread it ran on.
