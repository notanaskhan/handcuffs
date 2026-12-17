# 0017 — Turning on Electron's accessibility tree while an agent targets the app

**Status:** accepted (F065, 2026-12-17). Contract: docs/sprints/F065.md (Rev 2, Rev 3).

**Context.** Electron apps hide their accessibility tree until an assistive tool asks for it (spike finding
4: Cursor 24 → ~500 elements with the flag; Granola accepts it and stays opaque). Rendering the tree costs the
app CPU and memory (Electron: it "can significantly affect the performance of your app"; plan R10), and it's
a write to another app's state. Finding 14: Cursor's editor exposes no text even with the tree on.

**Decision.**
- **One attribute, one file.** We write only `AXManualAccessibility`, only on the application element, only
  `true` or `false`, from `HCAccess/RealAXFlagBackend.swift` (guardrail). `AXEnhancedUserInterface` is banned:
  VoiceOver owns it, it changes AppKit behaviour in non-Electron apps, and the spike saw no benefit.
- **Detection** is read-only: `<bundle>/Contents/Frameworks/Electron Framework.framework` is a directory.
  Nothing in the bundle is opened, loaded or run.
- **Balanced writes.** Electron counts requests: `true` +1, `false` −1, the tree comes on 2.0 s after the count
  turns positive, and VoiceOver overrides both. A `false` while the count is 0 calls
  `enableScreenReaderCompleteMode:NO` and **actively turns the tree off**, for every tool. So we send exactly
  one `false` per `true` we sent, per launch, and never a `false` without our own `true`. A timed-out call
  (`kAXErrorCannotComplete`) counts as applied, so nothing is ever sent twice. On current Electron a single
  `false` after the tree is built cancels our request but may leave the tree on until the app quits; we don't
  send extra `false`s to force it, because that would cancel another tool's request.
- **Only while targeted.** The client has no claim message, so the lease is ended by what it sees: the last
  agent holding it observes another app, 30 s without an observe of the app, every stop and exit (through F033's
  `SessionGuard` after-release step: held keys first, AX flags second, within a 0.5 s budget so it fits the
  brain's 1.0 s reap), the app going away (no call), and an unresponsive verdict.
- **Crash record.** The flag outlives our process, so each `true` is first recorded in
  `<run dir>/ax-flags-<pid>-<start ms>.json` (F033's hardened store, at most 4 entries). The next client start
  sends the balancing `false` only to the exact same launch (bundle id and launch ms) that is still Electron,
  right after F033's key replay, with the same `--no-release-replay` switch. A set we can't record isn't made.
- **Non-blocking settle.** The brain waits 2.25 s for an observation, less than Electron's 2.0 s delay plus a
  walk, so the probe never sleeps. It sets the flag during one observe (reported `ax_partial`) and re-measures
  with later observes' own walks: grown at ≥ 2.5 s → responsive; still not grown at ≥ 6.0 s → unresponsive,
  reported by shape (Granola → `opaque`), and the flag goes off at once.
- **Thresholds** (`ElectronShape`): `ax_rich` = ≥ 40 rows, ≥ 10 actionable, ≥ 1/4 named, no empty editable text
  area of ≥ 200 × 100 pt (finding 14), no budget/timeout cut, no errors; `opaque` = < 40 rows and < 10
  actionable; else `ax_partial`. Grown = rows ≥ max(2 × before, before + 20). From the spike: Cursor 24/6 →
  opaque before, ~500/179/31 % → rich after; Granola 12 → 13 → opaque. Non-Electron apps keep the native
  classification unchanged.
- **Never written:** while stopped, in Private mode (not even the private app; replay is deferred too), our
  own app, without a valid agent id, without Accessibility trust, past 4 recorded entries, when the record
  can't be written, after pid reuse, or with `HC_NO_AX_FLAG=1`.
- **Rehearsal (coordinator decision, flagged to the human).** The flag is an observation-enabling, reversible
  write to the target's accessibility mode. It posts no input and changes no document, so it is not an act: it
  isn't gated by F049 and is allowed in Rehearsal, after every refusal above.
- **No wire change.** `observation.capability` already carries the three classes.

**Security review fixes (F065 review, 2026-12-17).**
- A launch whose `false` failed is never acquired again until a retried `false` succeeds; the record is
  deduplicated as a backstop (a duplicate entry would make replay reject the whole file).
- The record is rewritten after every `false` (release, idle, switch, stop), so a kill between two `false`s
  doesn't replay one that was already sent. The 0.5 s release budget starts before the lease lock is taken.
- Symbol lookup (`dlopen`, `dlsym`) is banned in HCClient, HCAccess and the check tool, and the attribute name
  may not be assembled from string pieces outside the real backend.
- `hc-ax-probe-check` installs no Ctrl-C handler: it writes only to the self-made fixture, whose flag ends
  when the fixture quits, and a handler would need a second exception to F033's signal guardrail.

**Accepted residuals.**
- **Record-then-`true` window.** The record is written before the `true`; a kill in the microseconds between
  them leaves a record without a `true`, and the next start sends one `false` the app never got a `true` for.
  Likewise a kill between a `false` and its record rewrite replays that `false` once more. Both windows are
  one IPC call wide; the effect is one extra decrement of Electron's count (at count 0, the tree turns off).
- **Forged records.** A process running as the same user can write a valid record in the run dir. Replay then
  sends at most 4 `false`s per file to apps that are running, Electron and match exactly; it can never send a
  `true` or touch another attribute. A same-uid attacker can already do more than that through AX directly.
- **Electron's counter semantics** (source-read, v45.8.1) are confirmed only against the self-made fixture
  that mimics them; the manual check, and F072 on a real Electron app, must confirm them.

**Measured.** The manual check on the self-made `ElectronLike.app` (`make fixture-electron-like`,
`hc-ax-probe-check --write`) records time to the grown walk, rows before and after, verdict times and the
`false` result in the F065 evidence; pending until run (needs Accessibility for the host). Renderer CPU/memory
cost on a real Electron app is F072.

**Docs, checked 2026-12-17:**
- https://www.electronjs.org/docs/latest/tutorial/accessibility
- https://www.electronjs.org/docs/latest/api/app#appsetaccessibilitysupportenabledenabled-macos-windows
- https://www.electronjs.org/docs/latest/tutorial/application-distribution
- https://github.com/electron/electron/blob/main/shell/browser/mac/electron_application.mm (release v45.8.1)
- https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
- https://developer.apple.com/documentation/applicationservices/1460720-axisprocesstrusted
- https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
- https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout
- https://developer.apple.com/documentation/appkit/nsrunningapplication/bundleurl
