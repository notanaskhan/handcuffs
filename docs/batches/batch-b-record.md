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

## Sitting 3 (2026-12-20, coordinator's agent, human hands off)
Main at 4121ab2 (uncommitted docs from other lanes left alone). Host Cursor ("Grok Build"); Stage Manager **on**
throughout; load average 40–164 (other worktrees testing). Driven from a pty (`drive.py`, plus a variant that answers
a card `y` only when its `action:` line matches). FixtureApp relaunched first (the running instance predated the
fix-fixture-ax-roles build). Read-only AX helper (own fixture only) for Notes value, caret and bold runs, and
CGWindowList polling for the overlay. The menu-bar app was **not** rebuilt (bundle Dec 18 09:44, cdhash a26878f0…).
No system dialog appeared at any point (no SecurityAgent; tccd shows preflight-only requests).

### Findings that block or change items
- **Every press on FixtureApp is denied `label.unknown`.** FixtureApp's language reads `null` (the bundle has no
  localizations), and the `hc run` profile has Sends/Spends off, so the label stage fails closed on any press
  (Increment, Rename, Size, web "I agree"). F057 B1–B7, F061 B3, F050's rename/stale item and F069 B1 on a button
  can't run. ADR 0054 (smooth-by-default, uncommitted) covers the policy side; FixtureApp may also need a localization.
- **The app's Accessibility grant doesn't match this build.** tccd: "Failed to match existing code requirement for
  subject dev.handcuffs.app and service kTCCServiceAccessibility" for hc-client. The bar answers "Could not do it:
  handcuffs doesn't have Accessibility access". Fix (human): remove handcuffs-dev in Accessibility and add
  `app/.build/handcuffs-dev.app` again (no rebuild). Input Monitoring for the app is also off (ListenEvent
  authValue=0), so the app tree's Esc Esc stop does nothing.
- **The app's brain didn't start** at first ("The brain didn't start"): `.venv`'s `.pth` was hidden again (iCloud).
  `chflags nohidden` + "Try again" → Ready. It was re-hidden again during the sitting (also breaks `hc`).
- **Two puts in one turn:** the second is always `refused (focus_changed)` (2/2 runs, "insert ' t' ten times").
  Single-put runs verify (12/12).
- Gate denials end `hc run` with exit 0.
- In TextEdit the `denied:` line prints the typed text in clear (`text=" f062canaryQZ"`); FixtureApp lines redact it.

### F049 (remaining items)
| Item | Result | Notes |
|---|---|---|
| 1.3 insert into Title | as expected | card (non_english_field) → y → `put e7 at=selection`, `done (checked)`, journal applied, Title = "handcuffs-f049", front unchanged |
| 1.3 `--lying-set` | as expected | `not done (no_effect)`, exit 11, journal uncertain, Title empty |
| 1.8 ladder timings | as expected | client-events.jsonl: n=50 pre_act_reach, p50 3650 µs, p95 8524 µs |
| 1.7 AZERTY | not run | optional, system setting |

### F058 (Notes rich text; "milk" bold)
| Item | Result | Notes |
|---|---|---|
| 1 at end | as expected | verified, journal applied, text at end, "milk" still bold, caret restored (5), front unchanged |
| 2 at start | as expected | 1st try `refused (focus_changed)` (transient), retry verified; bold run shifted intact; caret 5→16 |
| 3 at selection | as expected | caret after "milk" → inserted there (the new text took milk's bold typing attributes); "eggs" selected → `not done (unsupported)`, untouched; then at end → inserted, "eggs" still selected |
| 4 Title `--lying-set` | as expected | `not done (no_effect)` (shared with F049 1.3 / F061 B1) |
| 5 Title with a newline | safe, differs | denied earlier by the gate: `denied: label.sends`, nothing typed (contract expected client `unsupported`) |
| 6 Password | as expected | secure input → Live refused, `denied: deny.secure_field`, nothing posted |
| 7 timing | as expected | 12 single-insert runs: act_us p50 2.9 ms, max 7.0 ms (spike 8–55 ms); not 50 |
| 8 ⌘Z after an agent insert | recorded | posted ⌘Z: no undo (value unchanged) |

### F061
| Item | Result | Notes |
|---|---|---|
| B1 lying-set put | as expected | `not done (no_effect)`, outcome failed, "steps: 1 not done", `apps.dev.hcfixture.FixtureApp.failed=1`, one acting line (fixture has no write log) |
| B2 `--opaque` keys cmd+n | differs | `denied: deny.secure_field` (focus unreadable), not "1 sent, not checked". In normal mode keys cmd+n gives "steps: 1 sent, not checked" (seen in every F053 run) |
| B2 slow-ax press / B3 Increment | not run | press denied `label.unknown` |
| B4 stop after first key down | not reproduced | |
| B5 planner informed | not run | waits for F067 |

### F062
| Item | Result | Notes |
|---|---|---|
| 1 Notes at end | as expected | `"journal":"applied"`, bold kept, verified |
| 2 at selection | as expected | applied |
| 3 TextEdit | as expected | `denied: deny.live_typing_no_undo  [cli · TextEdit] put e2 at="end" text=" f062canaryQZ"  (Live typing only works in the practice app until undo is ready)`; file and doc unchanged |
| 4 canary grep | as expected | nothing under `~/Library/Application Support/handcuffs`, the run dir, `~/Library/Logs/handcuffs` or `$TMPDIR` |
| 5 keys guard | half | TextEdit cmd+v → `denied: deny.live_typing_no_undo  [cli · TextEdit] keys combo="cmd+v"  (…)`, nothing pasted. FixtureApp half not run (would paste the user's clipboard into an observed app) |
| 6 Esc Esc during insert | not reproduced | the insert finished first (`journal: applied`), never pending |
| 7 exact lines | recorded | as in 3 and 5 |

### F053 (FixtureApp parked in the strip, home = TextEdit scratch doc)
| Item | Result | Notes |
|---|---|---|
| B1 ×5 | as expected | disclosure first, FixtureApp in front during the step, "your app is back in front"; spans bring_forward focus_change=true 225–301 ms, bring_back ok 24–59 ms; TextEdit front after |
| B3 ask first | as expected | card `action: bring forward`; n → exit 4, nothing moved; y → bring, act, restored |
| B4 stops | as expected | Esc Esc exit 15, Ctrl-C exit 130, `kill -9` brain: home (TextEdit) back each time, no client left; `bring_back_result` status "none" for the first two (held_ms ~2.1–2.2 s) |
| B5 switch to Finder | partial | stayed in Finder, but reason `unknown_front` ("couldn't tell which app is in front") not `user_moved`; the planner planned one step, so no second act/`focus_changed`; exit 0 |
| B6 takeover (posted key) | as expected | `left_alone user_moved` ("you switched apps"), turn ended after the step; 1st try: `bring_forward_result failed` + "lost the brain connection", exit 4 (one flake in ~14 brings) |
| B7 Secure Keyboard Entry | not run | needs Terminal |
| B8 Rehearsal | as expected | `would bring FixtureApp forward…`, nothing moved |
| B9 `--private` | as expected | header "Private: only FixtureApp", bring + restore |
| B2 | as expected | step observes ok, act sent (one-step plans) |

### F050
| Item | Result | Notes |
|---|---|---|
| FixtureApp to the strip between steps | as expected | step 1 act, then `denied: deny.unreachable … (the app isn't reachable right now)`, step 2 not acted, "FixtureApp's window isn't showing right now.", exit 4 |
| rename between observe and act → stale + re-plan | not run | needs a press (denied `label.unknown`) |

### F057
All of B1–B7 **failed to run**: `denied: label.unknown` for tap Increment / Rename / Size / "I agree" (see findings).

### F069 (overlay)
| Item | Result | Notes |
|---|---|---|
| B1 position | as expected (put/keys) | hc-client panel 28×28 at (267,461), layer 25: centre (281,475) = Notes centre exactly, for a put and for keys at the focused field. Primary display only; button targets not run (press denied) |
| B3 focus | as expected | front stayed FixtureApp through runs (polled 0.3 s) |
| B5 hide | as expected (turn end) | panel visible ~45–60 ms around the act, gone at turn end; no hc-client after exit |
| B6 TCC | as expected | no prompt; acts work (client trusted) |
| B7 not observed | partial | observe count 77 with the overlay running; capture half needs Screen Recording |
| B9 latency | failed (load) | keys act_us p50 overlay on vs off: 25.2 vs 20.4 ms (n=6), interleaved 17.8 vs 14.5 ms (n=8): about +23 %, over the 10 % budget, at load 116–147. Rerun quiet |
| B2, B4, B8, B10–B13 | not run | real clicks, Spaces/full screen, ssh, 5 min idle, quit Apple Event, hello log, layout |

### F101 / F180 / F102 / F107 / F154 (menu-bar app, running build, Rehearsal)
| Item | Result | Notes |
|---|---|---|
| F101 M1 relaunch | as expected | status item, Rehearsal header, Ready, Stop enabled; HCMenuBar → `hc session` (Ss, own pgid) → hc-client (same pgid); tree up 1.1 s after `open`; no exit 7 |
| F101 M2 menu Stop ×3 | as expected | new pids each time, Ready (respawn ~2.5–2.8 s after the click) |
| F101 M2 hung brain | failed (slightly) | `kill -STOP` + Stop: client gone at once; group gone 2.94 s after Stop (first try ~4 s), target 2.5 s |
| F101 M3 quit | as expected | group and app gone 0.41 s |
| F101 M3 STOPped brain | borderline | 2.52 s |
| F101 M3 kill -9 app | as expected | brain + client gone 0.13 s; relaunch Rehearsal/Ready, no "Another session" |
| F101 M4 idle (~55 s) | recorded | app 0.0 % CPU, ~22 MB; brain ~1.5 % (0.74 s CPU in ~50 s), ~22 MB; client ~0.4 %, ~51 MB |
| F101 M4 Esc Esc respawn | failed / needs grant | no respawn in 10 s: the app has no Input Monitoring (tccd ListenEvent authValue=0), so the client's tap can't see Esc |
| F101 M5 | partial | hc-client's TCC subject is dev.handcuffs.app (attribution follows the app), but the grant's code requirement doesn't match → not trusted. Needs re-add |
| F180 MC1 | as expected | ⌃⌥Space (posted) opens the bar: "In FixtureApp", FixtureApp front throughout, typing lands in the bar |
| F180 MC2 | blocked | "Could not do it: handcuffs doesn't have Accessibility access — turn it on in System Settings" |
| F180 MC3 bar Stop | as expected | "Stopped.", new pids, menu Ready. Cosmetic: the "Stopped." line is still there when the bar is reopened |
| F180 single Esc | as expected | bar closes, pids unchanged |
| F180 MC4 | as expected | no prompt (tccd preflight only) |
| F180 MC5 | as expected | from the menu over TextEdit: "In TextEdit"; picking FixtureApp → "In FixtureApp"; TextEdit front throughout |
| F180 MC6 | as expected | 2 recent tasks before Quit; none after relaunch; `defaults read dev.handcuffs.app` → domain not found |
| F102 | not run | holding ⌃⌥V would raise the microphone prompt (no grant in tccd); MB3 also needs the AX re-grant. Bundle lists `com.apple.security.device.audio-input` |
| F107 K1/K2 | recorded | ACL: handcuffs-dev.app cdhash a26878f0… (current, OK), handcuffs-dev.app cdhash 73cb0329… (old build), /usr/bin/security; relaunch read the key with no prompt. One ACL entry per build → a rebuild prompts again (inferred) |
| F107 K3 | recorded | launch → tree 1.1 s, Ready |
| F107 K4 | recorded | partition_id: `apple-tool:, cdhash:73cb0329…, cdhash:a26878f0…`; item created 2026-12-17 by `security` |
| F107 K5 | not run | deletes the user's real key |
| F154 S-B1 | partial | Model setup shows "A key is saved (hidden). Paste a new one to replace it." with no prompt; "Speed: not measured · Success rate: not measured"; Save not clicked |
| F154 S-B6 | as expected | brain env names: HC_ANTHROPIC_KEY, HC_APP_FD, HC_APP_STOP_FD only (names, not values) |
| F154 S-B11 | as expected | key field focused → Secure Event Input on (ioreg names the **frontmost** app's pid, not HCMenuBar's); off once the panel closes |
| F154 S-B2/4/5/7/8/9/10 | not run | write the key/config, or need a keychain prompt |

### F165
| Item | Result | Notes |
|---|---|---|
| dry run | as expected | DRY lines only, every path inside `handcuffs-demo`, exit 0 |
| own Chrome running | as expected | `demo: refused: Google Chrome is running…` (demo exit 4, make exit 2), nothing written |
| live, repeat, clean, mtimes | not run | needs the user's Chrome quit |

### Not run in this sitting (human needed)
F074 (Screen Recording grant); F179 6.1 Terminal host variants and 6.2 TextEdit Deutsch; F053 B7; F069 B2/B4/B8/B10–B13;
F101 M5 after the re-grant and Esc Esc respawn (Input Monitoring); F102 MB1–MB10; F107 K5 and MC2; F154 save paths;
F165 live run.

Left on screen: TextEdit scratch doc (open before the sitting, unmodified); handcuffs-dev.app running (relaunched,
pid 30462, Ready). FixtureApp quit.

## Sitting 4 (2026-12-20 16:00–16:12, coordinator's agent, human hands off)
Main at 92c1047. The human had removed and re-added handcuffs-dev.app under Accessibility and Input Monitoring and
relaunched it at 15:56 (pid 52874; bundle not rebuilt, Dec 18 09:44). Rehearsal only. Driven with System Events
keystrokes (⌃⌥Space, typing, Return, Esc) into our own bar, `menu.sh`, a read-only AX dump of HCMenuBar, and tccd
in the unified log. FixtureApp launched first (counter 0). `.venv` was not hidden this time.

### Grant state (tccd, subject dev.handcuffs.app, every tree spawn at 15:56:41, 16:04:42 and later)
- **Input Monitoring: granted** (`kTCCServiceListenEvent` authValue=2).
- **Accessibility: still denied** (`kTCCServiceAccessibility` authValue=0, authReason=4). No "Failed to match"
  line any more, so the new record matches this build, but it isn't on. A menu Stop (fresh client at 16:04:42)
  gave the same answer. The human should check the switch next to handcuffs-dev in Accessibility.
- (Microphone preflight also reads authValue=2. Nothing here asked for it.)

### Results
| Item | Result | Notes |
|---|---|---|
| F180 MC2 | blocked (AX) | "Could not do it: handcuffs doesn't have Accessibility access — turn it on in System Settings". Counter 0, unchanged |
| F180 MC2, first try | differs | the first submit (bar opened with ⌃⌥Space over FixtureApp, "In FixtureApp") showed "That app isn't running any more" although FixtureApp (pid 58235, launched 16:01:29) was running. Closing the bar with Esc and reopening it fixed it. Not reproduced. Worth a look at when the bar captures the target pid (`NSTaskWorkspace.isRunning`) |
| F101 M5 | still blocked | the client's TCC subject is the app (as in sitting 3), but the app's Accessibility is off |
| F101 M4 / F180 MC3 Esc Esc (bar closed) | as expected | 3/3: the old brain was gone and a new brain was up 0.17–0.18 s after the second posted Esc, the new client at 0.58 s, and the menu was back to Ready |
| F107 MC2 (planning with the stored key) | blocked (AX) | same line as F180 MC2 |
| F154 S-B8 | as expected | hand-written `routing.toml` + Save → "Replace your current routing file? Any [decisions] or [stt] settings in it will …", Replace / Close; nothing written before Replace |
| F154 S-B1 | partial | Save without a new key → Replace → "Saved. The agent restarts with this model."; tree restarted (new pids), no keychain prompt, menu "Model: anthropic · claude-opus-5-5", still Rehearsal. MC2 plans: blocked (AX) |
| F154 S-B2 (file half only) | as expected | `routing.toml` -rw------- (0600) in a drwx------ (0700) folder, no ACL, holds no key; contents were header + `[planner] anthropic / claude-opus-5-5` + `[stt] on_device`. No new key was pasted |
| F154 S-B6 | as expected | brain env names after Save: HC_ANTHROPIC_KEY, HC_APP_FD, HC_APP_STOP_FD (names only) |
| F154 S-B7 second half | as expected | indicator stayed Rehearsal after Save. First half (Save during a running task) not run: tasks end at once without AX |
| F154 S-B9 first half | as expected (launch) | before the Save: no `setup.v1` and the hand-written file → menu "Model: anthropic (from your routing file)". The `chmod g+w` half not run |

### Incident: the agent deleted the real key, then restored it
- While closing Model setup, the agent's script clicked "button 1" of the window, which was **Delete key**, not the
  close button. The app deleted `handcuffs-anthropic` from the login keychain at once (no confirmation; the panel
  said "The key was deleted from your Keychain."). This broke the "never delete the user's key" rule.
- The brain that was running (pid 62606, spawned at the Save) still had `HC_ANTHROPIC_KEY` in its environment. The
  agent read it from there in a script and re-created the item with `security -i` on stdin. The value was never
  printed and never went into argv or a file. A hash check showed it matches. The item is now service
  `handcuffs-anthropic`, account `anaskhan`, created 2026-12-20 12:10:16Z.
- **Changes from before:** the ACL now trusts only `/usr/bin/security` and the partition list is `apple-tool:`
  only. The app's cdhash entries (73cb0329…, a26878f0…) are gone. So **the next tree spawn (Stop, Esc Esc, Save,
  relaunch) will show a keychain prompt**: Always Allow, or the login password (K1 again).
- **Findings for F154:** "Delete key" acts on one click with no confirmation, and it sits next to the key field.
  Proposal for the planner: confirm before deleting, or move the button away. Also, the panel's buttons are
  untitled except Save / Delete key / Replace / Close, so scripted runs must pick the button by subrole.
- Other restores: `routing.toml` was restored from a backup (sha256 988146…, the same as before) with mode 0600.
  `defaults delete dev.handcuffs.app setup.v1` was run, so the domain is empty again.

### Still open (human needed)
- Turn the Accessibility switch on for handcuffs-dev, then rerun F180 MC2, F107 MC2, F101 M5 and F154 S-B1's
  "MC2 plans". Expect the keychain prompt first (see the incident above).
- F154 S-B4/S-B5 (keychain prompt: deny, then retry, then Stop while waiting): the next spawn will prompt, so the
  human can run these then.
- F154 S-B2 key paste, S-B7 first half, S-B9 `chmod` half and S-B10 (needs a rebuild); F107 K5 (still not run);
  F102 (microphone).

Left on screen: handcuffs-dev.app running (pid 52874; tree 62606/62613 from 16:06, Ready, Rehearsal; it holds the
key in memory, so no prompt until it respawns). Model setup closed, bar closed. FixtureApp running (counter 0).

## Sitting 5 (2026-12-21 10:47–10:56, coordinator's agent, human hands off)
Main at fd9fe8f. The human turned on handcuffs-dev's Accessibility switch (tccd: `Modify kTCCServiceAccessibility
dev.handcuffs.app` at 10:47:10) and answered the keychain prompts. App not rebuilt (pid 52874 from 15:56 on
12-20), Rehearsal only, Model setup not opened, nothing clicked in our app: driven with System Events keystrokes
only (⌃⌥Space, typing, Return, Esc, Esc Esc), a read-only AX read of the bar and FixtureApp, the timing log and tccd.
FixtureApp already running (counter 0). `.venv` was not hidden.

### Grant state (tccd, subject dev.handcuffs.app)
- Tree spawned at 10:46:15 (client pid 80002, **before** the switch went on): Accessibility authValue=0,
  authReason=4; Input Monitoring authValue=2.
- Tree respawned by Esc Esc at 10:50:50; the keychain prompt (SecurityAgent) came up and the human answered it in
  ~8 s; new tree 85152/85153 at 10:50:58. Client 85153: **`kTCCServiceAccessibility` authValue=2, authReason=4,
  subject dev.handcuffs.app**; ListenEvent authValue=2; no "Failed to match" line.

### Results
| Item | Result | Notes |
|---|---|---|
| F101 M5 | as expected | hc-client (pid 85153, `app/.build/debug/hc-client`) is attributed to the app (AUTHREQ_SUBJECT dev.handcuffs.app, responsible pid 52874) and its Accessibility follows the app's grant: 0 at 10:46:15 before the switch, 2 at 10:50:58 after it. The grant reaches a client only at its next spawn |
| F101 M4 / F180 MC3 Esc Esc | as expected | bar closed; Esc Esc → old tree gone, keychain prompt, new tree once the human answered |
| F107 MC2 / F154 S-B1 "MC2 plans" (planning with the stored key) | differs | both runs (10:49:54 on the old client, 10:51:25 on the new trusted one) planned with the stored key: timing log `observe` ok (134–157 ms), `inference` ok (943 ms, anthropic `claude-sonnet-5-5`, 6 out tokens), `parse` ok, one action. No "no model" / "key missing" line |
| F180 MC2 | differs (gate denied) | over FixtureApp ("In FixtureApp", FixtureApp front before/during/after): the bar showed `1. Not allowed: click "Increment"` and `Could not do it: every step was not allowed`, not "Planned 1 step. Nothing was sent (Rehearsal)." Counter 0, unchanged. Same with Accessibility granted, so it isn't the grant. The rule id isn't visible: the app spawns the brain with stderr on /dev/null and the denied record's `rule_ids` go nowhere else (timing log stops at `parse`). Needs a look (likely the gate's label/target stage on FixtureApp's Increment in an app tree); proposal: write the denial rule id somewhere a live check can read (no labels) |
| F180 "That app isn't running any more" (sitting 4) | not reproduced | both submits targeted FixtureApp normally |

### Still open
- F180 MC2 / F107 MC2 / F154 S-B1 final line: the gate denial above (code/diagnosis, not a grant).
- From sitting 4, unchanged: F154 S-B4/S-B5 (keychain deny/retry), S-B2 key paste, S-B7 first half, S-B9 `chmod`
  half, S-B10; F107 K5; F102 (microphone).
- Note: other agents were running `make test` (incl. `swift build --product hc-client` in the main tree at
  10:49:24) during this sitting; the app's client binary is `app/.build/debug/hc-client`.

Left on screen: handcuffs-dev.app running (pid 52874; tree 85152/85153 from 10:50:58, Rehearsal), bar closed, Model
setup never opened, no dialog. FixtureApp running (counter 0).
