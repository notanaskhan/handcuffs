# 0036 — The task bar: a Carbon hot key, a non-activating panel, progress labels to the app

**Status:** proposed (F180, 2026-12-17). Contract: docs/sprints/F180.md (Rev 1, Rev 2, plus the Rev 2.1 build
notes). Builds on ADR 0032 (the app supervises one session tree; the app channel). Superseded in part by
ADR 0051 (F185): a submit while a task runs replaces it; item 7's busy rule is gone (`busy` stays for an open mic).

**Context.** Spec US-1 says a task can be typed in the menu bar. F101 built the brain side (`task` on the app
channel, `run_one`) and no input UI. The bar must:
- open from the menu or a shortcut without changing the user's frontmost app, because that app is the target;
- show progress and a result without leaking run text into logs (S-14);
- never offer Live, arming or consent;
- stop through the same path as the menu's Stop.

## Decisions

**1. The shortcut uses Carbon `RegisterEventHotKey`.**
- The system delivers only the registered combination to the app. No other keys are observed, so no TCC service
  (Accessibility, Input Monitoring) is involved and no prompt appears.
- Checked in the installed SDK (CLT 27.3, MacOSX27.3.sdk):
  - `HIToolbox.framework/Headers/CarbonEvents.h:15484` declares `RegisterEventHotKey`, and `:15521` declares
    `UnregisterEventHotKey`. Both are `AVAILABLE_MAC_OS_X_VERSION_10_0_AND_LATER` and not deprecated.
  - `kEventHotKeyPressed = 5` (`:4693`). The symbols are exported by `HIToolbox.tbd`.
  - The header is ISO-8859-1, so search it with `grep -a`.
- Since macOS 15, registrations whose only modifiers are Option or Option+Shift fail with `-9868`. Apple
  Developer Forums thread 763878 (https://developer.apple.com/forums/thread/763878) explains this as an
  anti-keylogging change, later relaxed in 15.2. We don't depend on the relaxation: every shortcut must have ⌘
  or ⌃.
- **Refused:**
  - Esc with any modifiers (it is the stop gesture's key);
  - the push-to-talk key (F102 sets it in `ReservedKeys`);
  - ⌘Space and ⌃Space (macOS's own shortcuts);
  - any shortcut with neither ⌘ nor ⌃.
- **Presets:** ⌃⌥Space (the default), ⌃⌥⌘Space, ⌃⌥⌘T, and None. A refused shortcut never reaches the registrar.
  The shortcut is unregistered on Quit.
- **Rejected alternatives:**
  - `NSEvent.addGlobalMonitorForEvents`: key events need Accessibility trust.
  - CGEvent taps and IOHIDManager: both need Input Monitoring.
  - A third-party shortcut library: it would be a new dependency.
  - Guardrail G-T4 bans all of these in the app targets, and confines `import Carbon` to
    `HCMenuBar/HotkeyCarbon.swift`.

**2. The bar is a non-activating `NSPanel` that can become key.**
- The panel is set up as follows:
  - style mask `[.nonactivatingPanel, .titled, .fullSizeContentView]`, passed to the designated initialiser and
    never changed afterwards (a source scan checks this);
  - floating, on every Space, never hides on deactivation, never main;
  - shown with `orderFrontRegardless()` + `makeKey()`.
- The app stays an accessory app. Nothing in the app may call `NSApp.activate`, `activate(options:)`,
  `activateIgnoringOtherApps`, `NSRunningApplication….activate` or `makeKeyAndOrderFront` (guardrail G-T5,
  exact forms only; `DispatchSource.activate()` is fine).
- **SDK checks:**
  - `NSWindowStyleMaskNonactivatingPanel = 1 << 7` (NSWindow.h:66: "a panel that does not activate the owning
    application");
  - `becomesKeyOnlyIfNeeded` (NSPanel.h:16);
  - `frontmostApplication` (NSWorkspace.h:144).
- **Docs:**
  - https://developer.apple.com/documentation/appkit/nswindow/stylemask-swift.struct/nonactivatingpanel
  - https://developer.apple.com/documentation/appkit/nspanel
  - https://developer.apple.com/documentation/appkit/nsworkspace/frontmostapplication
- Unit tests can only pin the configuration. Manual check MC1 proves that typing works while FixtureApp stays
  frontmost.

**3. Progress lines may carry the target element's own label. This is flagged for the security review.**
- **What crosses, per step:**
  - the verb;
  - an event kind (`would_do`, `would_ask`, `would_heads_up`, `denied`);
  - `TargetInfo.label`, after `safe_text` and capped at 80 Unicode scalars;
  - the agent id and the app's bundle id.
- **What never crosses:** `near`, `value`, `role`, typed text and other args, rule ids, refs, model text, and the
  task text.
- **The label is withheld (null)** when:
  - the field is secure;
  - any redacting rule fired;
  - any arg was redacted;
  - the verb is `launch`;
  - the ref doesn't resolve.
- **Why this fits S-14:**
  - The channel is a private socketpair between two processes of one bundle.
  - The label is the user's own screen text shown back to them.
  - It is display-only, sanitised again in the app (40 scalars, controls and bidi removed), and logged by
    neither side. Canary tests check this.
- **Fallback if the review refuses:** `label` is always null. It's a one-line change in `hc/app/progress.py`, and
  mutant M17 shows the label tests exist.
- **Private mode** can't run in app trees (`private=False` is hard-coded). Whoever enables it there must revisit
  this rule.

**4. No free-text summary. This deviates from the feature text ("a short summary").**
- `result` carries an outcome enum, a reason enum and step counts.
- The app's fixed templates are the summary. In Rehearsal a finished plan says "Planned N steps. Nothing was sent
  (Rehearsal)." and never "Done".
- This keeps model and screen text out of results. Richer "what changed" summaries arrive with F061/F068, with
  their own minor bump and review.

**5. Target app (launch.md L17).**
- The target is the app that was frontmost when the bar was asked to open. It is captured in the hot key handler
  before anything is shown, or in `menuWillOpen` for the status menu.
- It must be a regular app with a valid bundle id, and never handcuffs (our bundle id plus the
  `dev.handcuffs.app` placeholder).
- It can be changed to another running app from the same filtered list. Choosing one never activates it.
- The full rule runs again at submit (a stale list can point at us or at an app that quit).
- The brain's S-3 hard deny is still the safety boundary.

**6. History** holds the last 10 tasks (cleaned text, app name, outcome) in memory only. It is cleared on Quit.
The only `UserDefaults` key the app writes is `HCTaskBarHotkey`.

**7. One result per task, and the F185 seams.**
- Each `task` carries an app-minted id (`tsk_` + 20 characters from `SystemRandomNumberGenerator`).
- The brain sends exactly one `result` per accepted id:
  - a busy refusal gets an immediate `failed/busy`;
  - a queued or unfinished task gets `stopped`, or `failed/client_lost` for a lost client, before `ended`;
  - a duplicate id is dropped with a fixed stderr line and no result.
- The outcome table is first-match and total (`hc/app/result.py`). The order is:
  1. queued but never started;
  2. stop;
  3. pre-turn stage;
  4. exit code;
  5. the counts, in this order: internal, confirm, ask, fail, planned/denied.
- **F185 changes two functions:**
  - `SubmitRule.decide` in the app (working → replace);
  - `AppTasks.accept` in the brain (cancel, then start).
- The app keeps progress lines only for the pending id.

**8. Import boundary.** `hc.app` may now import `core, safety, act` (plan § 2.1). The progress feed reads the
dispatcher's records and redacting rule ids and the resolver's labels. Nothing in `hc/session` or `hc/act`
changed.

## Hand-offs (also in progress.md)

- **AX focus while the bar is key.** The client's AX focused-app reads (`RealFrontmost.report()`) may report
  handcuffs while `NSWorkspace` still says the user's app is frontmost. MC7 records both readings. The F179 and
  F049 pre-act focus checks must allow for this.
- **The floating panel over the target counts as our own window** for coordinate clicks. Before any Live act from
  a bar task (F120/F049), the app must do one of two things, and F120's contract picks which:
  - hide the panel or give up key on submit; or
  - add the panel's frame to the self-window check (S-3).
- **F102** submits final transcripts through `TaskBarModel.submit`'s path, registers its key in
  `ReservedKeys.pushToTalk`, and validates its own key with `Hotkey.validate`.
- **F153** replaces the `confirm_unavailable` (and `needs_answer`) results.
- **F157** builds save, "again" and replay timing on the result line.
- **F120** never puts a Live control in the bar.

## Residuals

- A non-activating panel taking key focus is documented AppKit behaviour, but it is checked only manually (MC1).
  The same applies to whether the panel changes what AX clients report as focused (MC7).
- `RegisterEventHotKey` is a Carbon API. It is not deprecated in the 27.3 SDK, but Apple may restrict it further
  (as in 15.0). If it fails, "Type a task…" in the menu still works, and the menu shows the shortcut as not
  available.

## Update 2026-12-22 (chrome-task): the planner's question on the result line

Live, a planner `ask` in the app tree (no answer channel) paused the task with exit 11, which the result read as
`planner_failed` ("the model didn't answer properly"), after a misleading "Asking you before: ask you something"
step. Now (app channel 1.7):
- a paused `ask` is `cancelled` / `needs_answer`, and the result carries `question`: the planner's ask text,
  escaped and capped to 200 scalars by the brain, sanitised again by the app, never logged. The bar shows
  "<agent> asks: “…” — type your answer as a new task." This is the one exception to "no free text in a result";
  it is model text, so it is display only, like the confirmation card's untrusted fields (ADR 0053). A page could
  steer the question's wording (prompt injection); it can't act, and the user reads it as the agent's question;
- a Live `held` record for a verb that is never input (ask, say, look, find, wait) with an `allow` outcome is not
  a confirmation: it shows as a normal step, and `ask` shows no step at all (its question is the final line).

## Update 2026-12-22 (chrome-typing): a step the app couldn't do is not a check and not a denial

Live, three `put … replace` lines into Chrome's address bar were allowed by the gate and failed in the client
(`set` was not built: `failed/unsupported`). The feed counted them `denied` with no line, so the panel kept "✓
Typing into Google Chrome" and the end said "Partly finished: 3 not allowed." Now (app channel 1.8):
- progress kind `failed`: when a Live act shown as `acting` gets a result other than verified/unverifiable, the
  feed sends that step again (same number, verb and label) as `failed`. The panel replaces its line with
  "Couldn't …" and a cross; the bar shows "N. Didn't go through: …". Labels follow the same withholding rules;
- `result.reason` `steps_failed` may also go with `partial` (some steps ran, every step that didn't failed in
  the app): "Partly finished: N steps didn't go through." A gate denial among them keeps `partial` with no reason.
