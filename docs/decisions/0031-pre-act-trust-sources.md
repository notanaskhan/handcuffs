# 0031 — Pre-act trust sources: kernel host facts, the app's own language, re-check after waits, window-server visibility

Date: 2026-12-17 · Status: accepted (F179; contract docs/sprints/F179.md Rev 3)

## Context
Before F049 posts any input, four things the agent relies on came from sources that the target app, or a
parent process, controls (F030 security review (b), (c); F030 re-check; fix-off-stage security review):

1. **Host apps** (the agent must never act on the app hosting `hc`) came from `ps -o comm=`, which is argv[0].
   Any parent can rename itself (`exec -a`, setproctitle); Cursor's pty helper already reports
   "Cursor Helper: terminal pty-host".
2. **UI language** for the gate's English-only rules came from the Mac's preferred languages, not the app's.
3. **Focus after a wait**: a confirm card, a heads-up or an `ask` let the app change underneath, but the
   decision was ticketed against the observation from before the wait.
4. **Visibility under Stage Manager**: `ok` needed an on-screen window covering one of the app's AX frames.
   A hostile app in the strip can forge its AX frame to equal its thumbnail and read `ok`.

v1.0 asks for no Screen Recording (launch.md § 5).

## Decision
1. **Kernel facts for hosts** (`brain/hc/core/proc_path.py`, the second allow-listed ctypes module). Per hop:
   `sysctl({CTL_KERN, KERN_PROC, KERN_PROC_PID, pid})` → `struct kinfo_proc` (macOS 27.2 SDK
   `<sys/sysctl.h>`; sizeof 648; only `kp_proc.p_starttime` at offset 0 and `kp_eproc.e_ppid` at 560 are read,
   never the name fields), then `proc_pidpath` (`<libproc.h>`, 4096-byte buffer), then the kinfo_proc again;
   both reads must agree. `proc_pidinfo(PROC_PIDTBSDINFO)` was rejected: EPERM on root-owned `login`
   (Terminal's chain) and `sshd`. Any unreadable or changed hop makes the host unknown and `hc run` exits 8.
   `ps` is no longer used. The interpreter's own `.app` (Python.app) lands in the self ids: harmless.
2. **The app's own language** (protocol v1.2 `observation.app_language`). The client resolves the bundle's
   localizations (minus `Base`, else its development region) against the per-app, else global,
   `AppleLanguages` with `Bundle.preferredLocalizations(from:forPreferences:)`, always with an explicit list
   (nil would mean the client's own, i.e. the Mac's, languages). An app reads its language at launch, so a
   preferences file newer than the app's launch, an unreadable one, or an unknown launch date reports null.
   Electron apps report null (they localize themselves). The brain accepts only a BCP 47-like code; browsers
   stay None. **Null means non-English: every tap/pick and every typed text asks first**, and `hc run`
   prints "language of <App> unknown: every press and typed text will ask first."
3. **Wait barrier** (`brain/hc/session/refocus.py`). An `ask`, every confirm resolution
   (`ConfirmQueue.confirm(waited=)`, now required) and every `submit_confirmed` set it. In armed Live the next
   app-touching action re-observes first, on both Session paths, before the gate or the ticket: reach ok,
   same bundle and pid, a newer gen, the same focused fingerprint, the target fingerprint exactly once.
   A change refuses `deny.focus_moved`, a failed re-check `deny.recheck_failed`; no ticket is issued and the
   turn ends (exit 11; F068's loop will re-plan). The act keeps the judged gen; the client re-verifies by
   fingerprint. Rehearsal and unarmed Live never re-observe. `ask` no longer keeps focus.
4. **Window-server stage evidence** (`app/Sources/HCReach/StageEvidence.swift`). `ok` (and F052's
   `reachableNow`) needs an on-screen, layer-0 window with alpha ≥ 0.5, at least half on one display, and not
   strip-shaped (≤ 240 × 240 and wholly inside a 240 pt band at the display's left or right edge), whatever
   the Stage Manager preference says (any same-user app can write it). With Stage Manager on or unknown the
   existing AX-overlap rule still runs, against evidence windows only: forged AX frames can only remove `ok`.
   The client re-runs `Reach.check` fresh before every act (`PreActReach`, on the observe queue, never the
   stop-tap thread) and also requires the pid's launch date to match the observation's; otherwise
   `act_result refused/unreachable`. One `pre_act_reach` line (code and µs only) goes to
   `client-events.jsonl`.

## Platform facts (checked 2026-12-17, host macOS 27.2, client floor macOS 26)
- `CGWindowListCopyWindowInfo`: macOS 10.5+, not deprecated
  (https://developer.apple.com/documentation/coregraphics/cgwindowlistcopywindowinfo(_:_:)). Required keys
  include owner pid, layer, bounds, alpha (https://developer.apple.com/documentation/coregraphics/required-window-list-keys).
  Only the window name is gated by Screen Recording (WWDC19 session 701,
  https://developer.apple.com/videos/play/wwdc2019/701/); we read no names. Live evidence: bounds of another
  app's windows come back with `CGPreflightScreenCaptureAccess() == false`; a development build of
  `hc-reach-check` on this Mac read `screen_recording=false` and stage evidence (about 6 ms per check). The
  shipped tool doesn't call the preflight (capture APIs live only in HCCapture).
- ScreenCaptureKit `SCShareableContent` (macOS 12.3+) is the capture API and needs the Screen Recording
  grant: rejected for v1.0. It is the option if a later version asks for Screen Recording.
- `CGGetActiveDisplayList` / `CGDisplayBounds` (macOS 10.0+, no permission) give display frames in the same
  global space as window bounds.
- Measured thumbnails (macOS 27.2, 1512-wide display): 95×115 at (−177,238), 138×158 at (−137,235); animation
  frames 200×214 up to about 700×590, refused by the AX-overlap rule until about 53% of the AX frame.

## Consequences and residual risks
- **Language null is common.** On this Mac `~/Library/Preferences/.GlobalPreferences.plist` was rewritten
  today while Finder has run for a month, so long-running apps read null and every press asks. This is the
  fail-closed side of "a language change takes effect at relaunch"; batch B measures how often it happens
  (F179 R6 vii) and a follow-up may compare the `AppleLanguages` value instead of the file time.
- **Sandboxed apps' containers** are behind App Data TCC (macOS 14+). If batch B sees a prompt on the
  container stat, it is dropped and sandboxed apps report null; if the per-app value isn't readable through
  CFPreferences, their per-app language is unseen (the global rule still applies).
- **Honest small windows** (≤ 240 × 240) hugging a left or right display edge read `off_stage` / `off_space`.
- **A hostile decoy**: an app in the strip that shows a real, visible, full-size window on the stage area and
  forges its AX frame to match reads `ok`; that window is genuinely visible. During a strip-to-stage
  animation a forged AX frame equal to the current frame also reads `ok`, briefly, while the app really is
  coming on stage. F049's per-key focus check and pid-only posting bound both; a "settled" second read is
  proposed for F049/F051.
- **No production caller of `confirm` yet**: F068 wires the confirm loop; the barrier stands at both Session
  entries and guardrails make any new call site go through it.

## Update 2026-12-17: security review fixes (F179 delta on 598d820)
- **Interpreter apps never make a host** (MEDIUM 1). `org.python.python` and the bundle around the running
  interpreter (`kernel_path(os.getpid())`) stay in the self ids when found, but a chain whose only apps are
  interpreters is `host_none` (exit 8): hc started from ipython or Jupyter inside tmux would otherwise have
  passed with only Python.app and left the real terminal unprotected. Each parent must also have started no
  later than its child (else `host_unreadable`).
- **No silent global fallback for sandboxed apps** (MEDIUM 2). The per-app language is read with
  `CFPreferencesCopyValue(…, appID, kCFPreferencesCurrentUser, kCFPreferencesAnyHost)`, which reads that one
  domain only (https://developer.apple.com/documentation/corefoundation/cfpreferencescopyvalue(_:_:_:_:);
  `CFPreferencesCopyAppValue`, used before, falls back to the global domain). The global list is used only for
  an app known not to be sandboxed. Sandboxing comes from the app's signed entitlements on disk:
  `SecStaticCodeCreateWithPath` + `SecCodeCopySigningInformation(…, kSecCSRequirementInformation, …)` →
  `kSecCodeInfoEntitlementsDict` → `com.apple.security.app-sandbox`
  (https://developer.apple.com/documentation/security/seccodecopysigninginformation(_:_:_:),
  https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.app-sandbox).
  This reads the code signature only: no TCC prompt, nothing loaded or run, the signature not validated (an
  unreadable or missing one counts as sandboxed). Checked read-only on this Mac: Notes, Safari, TextEdit →
  sandboxed, Finder → not.
- **Self-localizing toolkits are null** like Electron: a bundle with `Contents/jbr`, `Contents/Java`,
  `Contents/runtime/Contents/Home` (Java/JetBrains), `QtCore.framework`, `FlutterMacOS.framework` or
  `Chromium Embedded Framework.framework`. Residual: any other toolkit that picks its own UI language reports
  its bundle's resolution.
- LOWs: `wait` marks the wait barrier like `ask`; the pre-act check treats an unknown launch date as
  unverified; the language lookup must be for the launch Reach verified.
- Backlog (coordinator): compare the `AppleLanguages` value captured at first sight (also the noise fix for
  null languages), stage-evidence transparency and occlusion, the unfamiliar-label confirm defence.
