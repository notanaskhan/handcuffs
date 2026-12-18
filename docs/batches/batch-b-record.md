# Batch B record (live checks)

Run 2026-12-18 by the coordinator (Claude), authorised by the human ("you perform all tests"). Live input only on
FixtureApp (dev.hcfixture.FixtureApp) and the scratch TextEdit file `$TMPDIR/handcuffs-batch-b.txt`. Driven from a
pty (scratch `drive.py`: types `go live` / card answers after the dwell), host app Cursor ("Grok Build"), not
Terminal. Main at 8e4eb05 + F061 (9ddec73) for the second sitting. Load average 11–60 during the runs.

## Part 0
- Fixtures built (`make fixture`, `make fixture-electron-like`). uv upgraded 0.7.19 → 0.13.17; `.venv` rebuilt on a
  uv-managed CPython 3.14.11 (`~/.local/share/uv/python/...`). Human chose option A for the interpreter.

## Part 1 (Stage Manager off)
| Item | Result | Notes |
|---|---|---|
| 1.1a wrong phrase | as expected | Rehearsal, exit 0 |
| 1.1b go live, read only | as expected | Live header, exit 0, nothing posted |
| 1.1c piped phrase | as expected | "needs you to type the phrase", Rehearsal, exit 0 |
| 1.1d Ctrl-C at prompt | as expected | exit 130, no hc-client left |
| 1.1e secure input | safe, wording differs | Live refused + Rehearsal, but the generic "can't watch the keyboard" line instead of the secure-entry line (secure input was held by the target itself at client start) |
| 1.1f Esc Esc while planning | as expected | exit 15, nothing posted (synthetic Esc posted via System Events triggers the stop tap) |
| 1.1g kill client | as expected | exit 6, no replay on rerun |
| 1.2 cmd+n | as expected | row 1000→1001, frontmost unchanged, no modifiers held. Before fix-focus-flag this was denied (15 cells claimed focus) |
| 1.3 insert | partial | FixtureApp Title/web-form Name can't take it (Title exposed as AXUnknown — fixture issue, fix-fixture-ax-roles; Name ignores AX writes → honest `not done (no_effect)`); TextEdit insert at end: card → y → `done (checked)`, text present. `--lying-set` not run (needs the fixture fix) |
| 1.4 Password | as expected | nothing typed (secure input → Live refused; gate deny.secure_field) |
| 1.5 frontmost race | as expected | `refused (focus_changed)`, no row |
| 1.6 posted Esc | accepted outcome | 1st done, 2nd refused focus_changed (Esc moved FixtureApp's focus) |
| 1.6 manual stop mid-run | as expected | one row, then exit 15, no modifiers held |
| 1.7 AZERTY | not run (optional) | |
| 1.8 ladder timings | not run | client-events.jsonl not written by this build |
| extra | as expected | activating the target while its Password field was focused (secure input on mid-Live) stopped the run (exit 15) |

## Part 2 (F183 card)
| Item | Result |
|---|---|
| 2.1 card, trusted lines first | as expected (`action: keys cmd+q`, `why: quits an app`); cosmetic: empty target/text lines on keys cards (backlog) |
| 2.2 n | as expected: declined, exit 11, FixtureApp running |
| 2.3 y | as expected: quit, `recheck` span present |
| 2.4 timeout | as expected: declined after 30 s, exit 11, running |
| 2.5 Esc Esc at card | as expected: "Confirmation cancelled: stopped.", exit 15, running |
| 2.6 piped y | as expected: Rehearsal, running |
| 2.7 "yes" | as expected: declined, running |
Before fix-confirm-tty every card cancelled itself on macOS (`/dev/tty` rdev 2/0).

## Part 3 (Stage Manager on)
- 3.1 strip vs stage: as expected (`off_stage evidence=0`, observe exit 4; on stage `ok evidence=1`, p50 6.6 ms).
- 3.2 thumbnails: partial — the strip thumbnail reads 97×116 at x=-225 (off-screen) in every state; within 240 pt;
  hover not measurable without Screen Recording.
- 3.3 off stage during the run: as expected (`deny.unreachable`, exit 4, no row); on stage: acts (row added).

## Part 4 (menu-bar app)
- 4.1 build/signing: as expected (adhoc; bad identity fails; bundle unchanged).
- 4.2 MC4: no TCC prompt window seen at the hotkey, but the bar couldn't be confirmed (the app's AX was unreadable).
- Launching the dev app froze it: BrainLocator open() of `.venv/bin/hc` on the main thread waited on macOS's
  "access files in your Documents folder" prompt (backlog). The human answered the dialog later.
- 4.3 interpreter: option A done. 4.4–4.7 not run yet.

## Part 6 (Rehearsal only)
- 6.1 host: from Cursor's terminal `--app com.todesktop.230313mzl4w4u92` → exit 8 "that app is the one running hc"
  (as expected); `--app FixtureApp` → exit 4 (off stage with Stage Manager on; not 8). Terminal/exec -a/ssh variants
  not run (no Terminal host in this sitting).
- 6.2 language baseline (10 reads each): FixtureApp 10× null (fixture bundle has no localizations), TextEdit 10× null
  sandboxed=true (security-review rule: sandboxed app without its own domain → unknown), ElectronLike 10× null (by
  design). ElectronLike Rehearsal: header note present; the planner chose `find "OK"`, so the per-press
  `always_confirm.non_english_ui` line was not exercised. TextEdit Deutsch (S2) not run (needs a System Settings
  change by the human).

## F057 / F053 (extra)
- F057 press on Increment: denied `label.unknown` (Increment exposed as AXUnknown — fixture issue, fix-fixture-ax-roles).
- F053 bring-forward: FixtureApp in the strip, TextEdit front → disclosure line, then `couldn't bring FixtureApp
  forward (unknown)`, exit 4, no row, TextEdit stays front, no modifiers held. Safe failure; feature not working
  live yet (suspected macOS cooperative activation) → fix-f053-activation investigation.

## F102 MB1 (push-to-talk permission)
- Failed: holding ⌃⌥V in handcuffs-dev.app never showed the microphone prompt, and the app never appeared under
  System Settings → Privacy & Security → Microphone. tccd logged "Prompting policy for hardened runtime; service:
  kTCCServiceMicrophone requires entitlement com.apple.security.device.audio-input", then "Policy disallows prompt
  for Sub:{dev.handcuffs.app}". HCMenuBar logged "AVAudioSession … Got Permission value 0".
- Cause: `sign.sh` signs with the hardened runtime but without the audio-input entitlement. Fixed on branch
  fix-mic-entitlement (`app/Support/HCMenuBar.entitlements`; ADR 0043 § 6). Rerun MB1 on a fresh `make app-dev`
  after `tccutil reset Microphone dev.handcuffs.app`.
- TCC responsibility: tccd's subject was the app, not hc-client, which supports the app's grant covering the
  client's capture. The rerun confirms it.

## Not run yet
Part 4.4–4.7, Part 5 (`make demo`), Part 6 (language/host), Part 8; F053 bring-forward, F057 press (fixture roles),
F102 PTT (MB1 rerun after fix-mic-entitlement, MB2–MB10), F107 K1–K5, F069/F154/F061 checks.
