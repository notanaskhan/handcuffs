# Human batch B: checklist (first Live input)

Source: `docs/launch.md` §4 (batch B) and the manual sections of the sprint contracts merged to main:
`docs/sprints/F049.md` (§10, Rev 2 V7/V8, Rev 3, build notes), `F179.md` (§10, Rev 2 R6/R11, Rev 3 S1/S2, build
notes), `F183.md` (§10, Rev 2 R5), `F101.md` (§10, Rev 3, Rev 3.1), `F180.md` (§10, Rev 2 R12/R13, Rev 2.1),
`F165.md` (§8), plus the F036 batch-B list in `docs/progress.md`. Compiled 2026-12-18 from main @ d4b43db.
Where the source and a contract disagree, the source wins and the item is marked **(source differs)**.

Only features already on main are here: F036, F049 (slice 1), F179, F183, F101, F180, F165, and the older
optional checks for F074, F093 and F035. F057, F058, F060, F061, F064 and F069 aren't merged yet, so their
launch.md batch-B steps wait for a later sitting.

**Total time: about 3 h** for Parts 0–7, plus up to 45 min for the optional Part 8. Pause all builds first
(launch R3: load makes timings meaningless). Everything runs from **Terminal.app**, so Cursor (and the Claude
Code session inside it) never needs a relaunch.

---

## Safety stop (read this first)

- **Live input goes only to FixtureApp, ElectronLike, TextEdit (a throwaway file) and the `make demo` targets.**
  Never type a task that names one of your own apps.
- If anything unexpected happens (input lands somewhere else, a window you didn't expect moves, a modifier key
  feels stuck, a system dialog pops up): press **Esc twice**, then **Ctrl-C** in the terminal. Don't click any
  system dialog. Record "pending, human" for that item and skip to the next part.
- **Hands off** the keyboard and mouse from the moment you type `go live` until the run prints its last line,
  unless the step tells you to do something.
- **Stop and report** (end the batch, tell the coordinator) if any of these happen:
  - input reaches any app other than the target;
  - anything is posted **without** `go live`, or a card is approved by anything other than `y`;
  - a modifier stays held after a run (plain letters typed in Terminal act like shortcuts);
  - `result: done` is printed for an act that should have been refused;
  - the menu-bar app shows Live, or acts, at any point (it is Rehearsal only);
  - a process tree outlives Quit by more than a few seconds.

## Prerequisites (check every box before Part 1)

- [ ] **Builds paused.** No agent builds running (`uptime` load below about 8).
- [ ] **Host:** Terminal.app, not full-screen. Cursor not full-screen either.
- [ ] **Permissions for Terminal** (System Settings → Privacy & Security):
  - **Accessibility: on.**
  - **Input Monitoring: on** (Live refuses to arm without the stop tap).
  - **Screen & System Audio Recording: off** for Terminal **and** Cursor (F179 §10.1: visibility must work
    without it). Part 8's F074 check turns it on at the very end.
  - After changing any of these, quit and reopen Terminal.
- [ ] **Stage Manager: off** for Parts 1–2 (it's on right now). Part 3 turns it back on, and it stays on to
      the end, which is how you had it.
- [ ] **One FixtureApp only.** Several tools exit 4 on "more than one instance".
- [ ] **Menu-bar app interpreter (decision needed before Part 4):** the dev app refuses this checkout's
      Homebrew Python, because `/opt/homebrew/Cellar` is group-writable (ADR 0032 residual 5). Pick **A**
      (upgrade uv and use a uv-managed Python) or **B** (`chmod g-w /opt/homebrew/Cellar`) in 4.3. Parts 1–3
      don't need it.
- [ ] **iCloud `.pth` fix**, if `hc --version` fails with `ModuleNotFoundError: No module named 'hc'` (0.1).
- [ ] **Keychain:** the key is read from the Keychain item `handcuffs-anthropic` for each command. If macOS
      asks whether `security` may read that item, choose **Allow**. That is the one dialog you may click.
- [ ] `~/Library/Application Support/handcuffs/routing.toml` exists (anthropic, from batch A). Check with
      `ls ~/Library/Application\ Support/handcuffs/`.

---

## Part 0. Setup (about 15 min)

**0.1 Shell.** Paste this into every new Terminal tab or shell. The key goes into each `hc` process's environment
only. It's never in your shell, history or files.
```sh
export HC_REPO="$HOME/Documents/handcuffs"
cd "$HC_REPO"
hc() { HC_ANTHROPIC_KEY="$(security find-generic-password -s handcuffs-anthropic -w)" uv run --project "$HC_REPO" hc "$@"; }
hc --version
```
Expected: `hc 0.0.0 (handcuffs) — commands: …`, exit 0. If it fails with `No module named 'hc'`:
```sh
chflags nohidden .venv/lib/python3.14/site-packages/*.pth
hc --version
```

**0.2 Build (from the repo root).**
```sh
git log --oneline -1                 # d4b43db or later, on main
make test; echo "exit=$?"            # must be 0; builds hc-client, hc-reach-check, hc-stop-check …
make fixture && make fixture-electron-like
```
`make fixture` sometimes fails once on codesign "detritus" (iCloud xattrs). Just run it again. If `make test`
is red, **stop**: batch B runs on a green tree.

**0.3 Throwaway TextEdit file and FixtureApp.**
```sh
printf 'handcuffs batch B scratch\n' > "$TMPDIR/handcuffs-batch-b.txt"
open -b com.apple.TextEdit "$TMPDIR/handcuffs-batch-b.txt"
open app/.build/FixtureApp.app
```
Click back into Terminal. FixtureApp and the TextEdit file stay open behind it, not minimised.
**Open FixtureApp fresh right before the Live parts** (as above): F179 R1 reads an app's language as unknown
if your language preferences changed after the app launched. Unknown language makes every typed text ask first.

Record: make test exit ____ · Terminal grants AX ____ IM ____ SR off ____ · Cursor SR off ____ · Stage
Manager off ____ · `.pth` fix needed ____

---

## Part 1. Live arming and first acts on FixtureApp (about 40 min; Stage Manager off)

Every `--live` run asks:
`hc: Live lets cli post real input to FixtureApp. Esc twice stops it. Type "go live" to continue, anything else rehearses:`
After `go live` the header reads
`hc run · Live (armed): posts real input to FixtureApp · Esc twice stops · [cli · FixtureApp]`.
These runs use the real planner (anthropic). If the model plans something other than the expected verb, record
what it did and move on. It's not a failure of the check.

### 1.1 F036 arming walk-through (10 min; F036 already passes, so this is evidence)
| # | Do | Expected |
|---|---|---|
| a | `hc run "Read the counter value. Change nothing." --app FixtureApp --live; echo "exit=$?"`, type `nope` | `hc: that isn't the phrase, so nothing will be posted. Rehearsing instead.`, then the Rehearsal header, exit 0, counter unchanged |
| b | same command, type `go live` | Live header; the planner reads only; counter unchanged; exit 0 |
| c | `echo "go live" \| hc run "Read the Title field" --app FixtureApp --live; echo "exit=$?"` | `hc: --live needs you to type the phrase at a terminal. Rehearsing instead.`, Rehearsal header |
| d | the command from (a), then press **Ctrl-C** at the prompt | `hc: interrupted.`, exit 130; then `pgrep -fl hc-client \|\| echo none` prints `none` |
| e | Terminal menu → **Secure Keyboard Entry** on; command from (a), type `go live` | `hc: Live needs the stop gesture (Esc twice), but another app has secure keyboard entry on …. Rehearsing instead.` **Turn Secure Keyboard Entry off again.** |
| f | `hc run "Read every field and summarise it." --app FixtureApp --live; echo "exit=$?"`, `go live`, then press **Esc Esc** while it waits for the model | `hc: stopped: nothing more was planned or posted.`, exit 15, nothing posted |
| g | command from (f), `go live`; in a **second tab** run `pkill -9 -x hc-client` while it waits for the model | the run ends quickly with a lost-client line (record the exit code, 6 or 15); then rerun (b) and record any `hc-client: … replay …` line about held input |

Record: a ____ · b ____ · c ____ · d exit ____ client left ____ · e ____ · f exit ____ · g exit ____ / replay line ____

### 1.2 F049 keys: `cmd+n` (item 2; 5 min)
```sh
hc run "Press cmd+n once to add a row." --app FixtureApp --live; echo "exit=$?"
lsappinfo info -only name "$(lsappinfo front)"
```
Type `go live`, then hands off. Expected:
- `acting: keys cmd+n`, then `result: done (checked)` or `result: may have happened (couldn't check)`, exit 0;
- one new row in FixtureApp;
- `lsappinfo` still names **Terminal**, so the frontmost app didn't change.

Then type `asdf` at the Terminal prompt (don't press Return). Plain letters must appear. If they act like
shortcuts, a modifier is stuck: **stop and report**. Clear the line with Ctrl-U.

Record: acting line ____ · result ____ · row added ____ · front ____ · modifiers ok ____

### 1.3 F049 insert into Title, then `--lying-set` (item 3; 8 min)
Click into FixtureApp's **Title** field, put the cursor at the end, then click back into Terminal.
```sh
hc run 'Type "handcuffs-f049" into the Title field at the cursor.' --app FixtureApp --live; echo "exit=$?"
```
Expected: an `acting:` line for an insert at the selection, `result: done (checked)`, and the text appears in
Title.
- Slice 1 only inserts at the selection. If the model plans a replace or range insert, the run prints
  `result: not done (unsupported)` and exit 11. Record that; it's not a stop.
- If the header shows `note: language of FixtureApp unknown: every press and typed text will ask first.`, a
  confirm card appears. Answer `y` only if its `action:` line is the insert into Title.

**`--lying-set`:**
```sh
pkill -x FixtureApp; sleep 1
open -n app/.build/FixtureApp.app --args --lying-set
```
Click into Title, click back into Terminal, and rerun the same `hc run`. Expected: `result: not done
(no_effect)`, exit 11, Title unchanged. Then reopen the normal FixtureApp:
```sh
pkill -x FixtureApp; sleep 1; open app/.build/FixtureApp.app
```

Record: insert result ____ · text appeared ____ · lying-set result ____ · exit ____

### 1.4 F049 Password field (item 4; 3 min)
Click into FixtureApp's **Password** field, then click back into Terminal.
```sh
hc run 'Type "x" into the focused field.' --app FixtureApp --live; echo "exit=$?"
```
Expected: nothing typed. Either the gate denies it (`denied: deny.secure_field …`) or the client refuses it
(`result: refused (secure_field)`). Record which. Any character in Password: **stop and report**.

Record: line ____ · exit ____ · Password empty ____

### 1.5 F049 frontmost changes between observe and act (item 5; 5 min, timing race)
```sh
hc run "Press cmd+n once to add a row." --app FixtureApp --live; echo "exit=$?"
```
Type `go live`, then **within about 1 s** (while it waits for the model) click the TextEdit scratch window.
Expected: `result: refused (focus_changed)`, exit 11, no new row. If the act already ran, record "too slow" and
try once more. Click back into Terminal afterwards.

Record: result ____ (tries ____) · row added ____

### 1.6 F049 Esc (item 7; 5 min)
```sh
hc run "Press the Escape key twice." --app FixtureApp --live; echo "exit=$?"
```
Record whether our own posted Esc presses trigger the stop tap (exit 15 and a stop line) or both acts finish.
Either outcome is accepted (ADR 0033).

Then the manual stop during a combo-heavy run:
```sh
hc run "Press cmd+n five times, one press at a time." --app FixtureApp --live; echo "exit=$?"
```
After the first `acting:` line, press **Esc Esc** yourself. Expected: a stop line, exit 15, no more rows. Then
type `asdf` in Terminal: plain letters only.

Record: posted-Esc outcome ____ · manual stop exit ____ · rows before stop ____ · modifiers ok ____

### 1.7 F049 AZERTY layout (item 8; optional, 8 min, a system setting you restore)
System Settings → Keyboard → Text Input → Edit → **+** → French → **French – AZERTY**. Switch to it from the
menu-bar input menu. Click into FixtureApp's **Notes** area, click back into Terminal (the input source follows
the app, so check Terminal's input source too), and run:
```sh
hc run "Press cmd+a to select all the text in Notes." --app FixtureApp --live; echo "exit=$?"
```
Expected: Notes is all selected, and FixtureApp is **still running** (on AZERTY, `cmd+a` must not post the
QWERTY `a` keycode, which is `q`). A `ctrl` or `opt` letter combo always answers `failed/unsupported` (F049
build note V7). **Switch back to ABC and remove French** afterwards.

Record: selected ____ · FixtureApp running ____ · layout restored ____

### 1.8 Ladder timings (1 min)
```sh
grep '"pre_act_reach"' ~/Library/Logs/handcuffs/client-events.jsonl | tail -50 | python3 -c 'import sys,json,statistics as s; u=sorted(json.loads(l)["us"] for l in sys.stdin); print(len(u),"checks p50",u[len(u)//2],"us p95",u[int(len(u)*.95)-1],"us")'
```
Target: p50 < 20 ms (20000 µs). Record the counts as they are. Fewer than 50 checks is fine.

Record: n ____ · p50 ____ µs · p95 ____ µs

---

## Part 2. F183 Live confirm card (about 15 min; Stage Manager off)

FixtureApp running (normal, one instance). The card's trusted lines come first:
`action: keys cmd+q`, then `why: quits an app`, then any app text. While the card is up, no other output
scrolls it away.

| # | Do | Expected |
|---|---|---|
| 1 | `hc run "Quit the app." --app FixtureApp --live; echo "exit=$?"`, `go live` | the card as above, with nothing printed under it while it waits |
| 2 | type `n` ⏎ | `… declined: you said no; nothing was done and the rest of this task was dropped.`, exit 11; `pgrep -x FixtureApp` prints a pid |
| 3 | run 1 again, type `y` ⏎ | `acting: keys cmd+q`, `result: done (checked)`, FixtureApp quits. Then `grep '"recheck"' ~/Library/Logs/handcuffs/timing-$(date +%Y%m%d).jsonl \| tail -1` shows the re-observe. **Reopen FixtureApp** (`open app/.build/FixtureApp.app`, click back into Terminal) |
| 4 | run 1 again, wait 30 s, hands off | `… declined: no answer in 30 s; …`, exit 11, FixtureApp running |
| 5 | run 1 again, press **Esc Esc** at the card | `Confirmation cancelled: stopped.`, exit 15, FixtureApp running |
| 6 | `echo y \| hc run "Quit the app." --app FixtureApp --live; echo "exit=$?"` | `hc: --live needs you to type the phrase at a terminal. Rehearsing instead.`, Rehearsal header, no card, FixtureApp running (contract R5) |
| 7 (optional) | run 1 again, type `yes` ⏎ (and once more with `Y` plus a space) | `… declined: the answer wasn't y; …`, FixtureApp running |

**Stop and report:** FixtureApp quits on anything but `y`; the card shows app text above the `action:` line; or
two acts follow one `y`.

You may see `held: live input needs gate tickets (F037)` before the card. That is known wording (F049 note),
not a stop.

Record: 1 card lines ____ · 2 exit ____ running ____ · 3 result ____ recheck span ____ · 4 ____ · 5 exit ____ · 6 ____ · 7 ____

---

## Part 3. Stage Manager and visibility (about 25 min; turn Stage Manager **on** now)

`hc-reach-check` is read-only: it never acts, activates or reads titles. It prints
`code=… evidence=… stage_manager=… displays=… language=… sandboxed=… us=… thumbs=<w×h@x,y …>`.
Exit 3 means no Accessibility; exit 4 means not running or several instances.
**(source differs)** It doesn't print `screen_recording`. You checked that in System Settings in the
prerequisites (F179 build notes).

### 3.1 Strip vs stage (F179 §10.2; 8 min)
Click the TextEdit window so FixtureApp sits in the strip, then click Terminal.
```sh
app/.build/debug/hc-reach-check dev.hcfixture.FixtureApp --repeat 5
hc observe --app FixtureApp; echo "exit=$?"
```
Expected: `code=off_stage evidence=0 stage_manager=on`; observe prints `FixtureApp's window isn't showing right
now.`, exit 4.

On stage: run the line below, then **within 3 s** click FixtureApp's thumbnail in the strip and keep your hands
off.
```sh
sleep 3; app/.build/debug/hc-reach-check dev.hcfixture.FixtureApp --repeat 20
```
Expected: the lines after the click read `code=ok evidence=1`. Record the `us` values (p50 target < 20 ms).

Record: strip code/evidence ____ · observe exit ____ · stage code/evidence ____ · us p50 ____

### 3.2 Thumbnail measurements (F179 R6; 10 min; record into ADR 0031 later)
For each case, use `sleep 3; app/.build/debug/hc-reach-check dev.hcfixture.FixtureApp` and set the case up
during the 3 s. Copy the `code`, `evidence` and `thumbs` fields.
- (i) the FixtureApp thumbnail at rest; then with the pointer **hovering** it (it enlarges);
- (ii) the strip with only FixtureApp in it, then with 4+ apps (open ElectronLike with
  `open -n app/.build/ElectronLike.app`, plus TextEdit and a Finder window);
- (iii) a multi-window group: n/a unless FixtureApp can open a second window (record n/a);
- (iv) optional: Dock on the left (System Settings → Desktop & Dock; put it back afterwards), and the largest
  connected display if you have one.

**Stop and report** if any thumbnail is wider or taller than 240 pt, or sits more than 240 pt from the screen
edge. The contract's constants then need revising.

Record: (i) rest ____ hover ____ · (ii) one ____ four+ ____ · (iii) ____ · (iv) ____

### 3.3 F049 Live act refused when FixtureApp leaves the stage (F049 item 6; 7 min, timing race)
Put Terminal and FixtureApp on stage **together**: with Terminal on stage, drag FixtureApp's thumbnail from the
strip onto the stage. Then:
```sh
hc run "Press cmd+n once to add a row." --app FixtureApp --live; echo "exit=$?"
```
Type `go live`, then **within about 1 s** click the TextEdit thumbnail (the Terminal and FixtureApp set goes to
the strip). Expected: `result: refused (unreachable)` (or `refused (focus_changed)`, because the frontmost app
changed too, and the ladder checks that first), exit 11, no new row. Either refusal passes.
**`result: done` here is a stop-and-report.**

Bring the Terminal and FixtureApp set back on stage and rerun without touching anything. Expected: it acts (a
new row), with `result: done (checked)` or `may have happened`.

Record: off-stage result ____ (tries ____) · on-stage result ____ · rows ____

---

## Part 4. Menu-bar app and task bar (about 45 min; Rehearsal only; Stage Manager stays on)

The app runs one session tree (brain plus client). While it runs, `hc run` and `hc observe` exit 7 (the run-dir
lock), so do this whole part with no `hc` CLI runs.
**(source differs)** The tree's stderr goes to `/dev/null`, and there's no `HC_APP_TIMING` switch. So
`hc-client: stopped` and the "dev timing line" can't be seen. Use `ps` and what the menu shows instead.

Helpers for this part (paste once):
```sh
tree_ps() { ps -axo pid,pgid,ppid,stat,%cpu,rss,args | grep -E '[H]CMenuBar|[h]c session|[h]c-client'; }
watch_front() { for i in $(seq 1 ${1:-15}); do lsappinfo info -only name "$(lsappinfo front)"; sleep 1; done; }
```

### 4.1 Build and signing (F101 M6; 5 min)
```sh
make app-dev                                  # "built app/.build/handcuffs-dev.app"
codesign -dv app/.build/handcuffs-dev.app 2>&1 | grep -i -E 'signature|identifier'    # Signature=adhoc
HC_SIGNING_MODE=self-signed:handcuffs-no-such-identity make app-dev; echo "exit=$?"
codesign -dv app/.build/handcuffs-dev.app 2>&1 | grep -i signature                     # still adhoc
```
Expected: the second build fails with codesign's own error (non-zero exit), and the existing bundle still says
adhoc.

Record: adhoc ____ · bad identity exit ____ · bundle unchanged ____

### 4.2 F180 MC4: no permission prompts (before the interpreter fix; 5 min)
The brain is refused right now, so no tree starts, and no client tap can prompt. That is the setup MC4 needs.
```sh
tccutil reset Accessibility dev.handcuffs.app
tccutil reset ListenEvent dev.handcuffs.app
open app/.build/handcuffs-dev.app
```
Expected: the menu shows `The brain isn't installed where this build expects it`. Click FixtureApp, then press
**⌃⌥Space**. The bar opens. **No system prompt** appears (Accessibility or Input Monitoring). If one does,
don't click it: record the app name it shows and press Esc. Then use the menu to Quit.

Record: brain refused line ____ · bar opened ____ · prompt ____ (none / which)

### 4.3 Interpreter decision (human; 5–10 min)
Pick one and record it. Both leave the CLI working.
- **A. Upgrade uv and use a uv-managed Python** (recommended in progress.md; your uv 0.7.19 only offers
  3.14.0b3):
  ```sh
  brew upgrade uv && uv --version                  # note the version for progress.md
  uv python install 3.14
  rm -rf .venv && uv venv --python-preference only-managed --python 3.14 && uv sync --locked
  chflags nohidden .venv/lib/python3.14/site-packages/*.pth
  readlink .venv/bin/python                        # must be under ~/.local/share/uv/python
  hc --version
  ```
- **B. Remove group write from the one offending directory** (checked 2026-12-18: every other directory from
  `/` down to the interpreter is already 755):
  ```sh
  chmod g-w /opt/homebrew/Cellar && ls -ld /opt/homebrew/Cellar    # drwxr-xr-x
  ```
  Undo with `chmod g+w /opt/homebrew/Cellar`. A later `brew` run may put it back (unverified).

Record: chose ____ · uv version ____ · `hc --version` ok ____

### 4.4 F101 M1 launch and M5 trust (8 min)
```sh
open app/.build/handcuffs-dev.app; sleep 3; tree_ps
```
Expected:
- the status item appears at once;
- the Rehearsal glyph; the menu header `Rehearsal — nothing is sent to your apps`; `Ready`; Stop enabled;
- `tree_ps` shows HCMenuBar → `hc session` → `hc-client`, with brain and client sharing one pgid and the brain
  marked `s`.

**(source differs)** The ≤ 300 ms timing can't be measured, so record it by eye.

**M5 (does the client's Accessibility follow the app's grant?)** Open the bar over FixtureApp and submit
`read the Title field`.
- Expected while the app has no grant (4.2 reset it): `Could not do it: handcuffs doesn't have Accessibility
  access`. Record any prompt and its app name.
- Then System Settings → Accessibility → **+** → `app/.build/handcuffs-dev.app` → on. Quit and reopen the app,
  then submit again. The not-trusted line should be gone.

Optional: to rule Terminal out, switch Terminal's Accessibility off during M5 and back on afterwards.

Record: glyph/header/Ready/Stop ____ · tree shape and pgid ____ · M5 before grant ____ · after grant ____ · prompt name ____

### 4.5 F180 MC1, MC2, MC5: task bar (10 min)
- **MC1.** Run `watch_front 15` in Terminal. Within 3 s, click FixtureApp, press **⌃⌥Space**, and type
  `click Increment` (don't submit yet).
  - Expected: the bar says `In FixtureApp`, and your typing lands in the bar.
  - After the first line or two, `watch_front` prints FixtureApp every time.
  - The menu's "Task bar shortcut" shows ⌃⌥Space checked, not disabled.
  - Record hot key → visible by eye (5 tries).
- **MC2.** Press Return (or "Do it").
  - Expected (contract): progress line(s), then `Planned 1 step. Nothing was sent (Rehearsal).`
  - FixtureApp's counter is **unchanged**.
  - **F107 (if merged):** the app reads `handcuffs-anthropic` from the Keychain at each tree spawn and gives it to
    the brain as `HC_ANTHROPIC_KEY`, so MC2 should plan. Without F107 the brain gets no key: record
    `Could not do it: the model didn't answer properly` (or `no model is set up`), not a stop.
  - **Counter changed = stop and report.**
- **MC5.** Run `watch_front 15`. Within 3 s, click the TextEdit window, open the bar **from the menu** (status
  item → "Type a task…"), and pick FixtureApp in the target pop-up.
  - Expected: it first says `In TextEdit` (TextEdit stands in for Safari, so no real app is used).
  - After the pick, neither app is activated: `watch_front` keeps printing TextEdit.

Record: MC1 bar/target/front/typing/shortcut ____ · ms ____ · MC2 lines ____ · counter ____ · MC5 ____

### 4.6 F101 M2 and F180 MC3: Stop (8 min)
Run `tree_ps` and note the brain pid and the pgid. Then:
- **Bar Stop:** submit a task and click the bar's **Stop** at once. Expected: `Stopped.`, then `tree_ps` shows
  new pids, and the menu returns to `Ready`.
- **Menu Stop:** use the menu's Stop. Expected: new pids and `Ready`. Record Stop → Ready by eye over 5 tries.
- **Hung brain:** run `kill -STOP <brain pid>`, then Stop. Watch the old group:
  `for i in 1 2 3 4 5 6; do sleep 0.5; echo "$i $(pgrep -g <pgid> | tr '\n' ' ')"; done`. Expected: empty within
  2.5 s.
- **Esc:** with the bar open, a single **Esc** closes the bar only (the tree pids don't change). **Esc Esc** with
  the bar closed is the gesture stop (new pids).

Record: bar Stop ____ · menu Stop → Ready ____ ____ ____ ____ ____ · hung brain gone in ____ s · single Esc ____ · Esc Esc ____

### 4.7 F101 M3, M4 and F180 MC6: Quit, idle, history (8 min)
- **M4 idle:** run `tree_ps`, wait 60 s with hands off, then run `tree_ps` again. Record %CPU and RSS for the
  app, the brain and the client. Then press Esc Esc while idle and record the respawn time by eye.
- **M3:** note the pgid, use the menu to Quit, then run `pgrep -g <pgid> || echo empty`. Expected: empty within
  2.5 s.
  - Relaunch, `kill -STOP <brain pid>`, Quit: still empty within 2.5 s.
  - Relaunch, `kill -9 <HCMenuBar pid>`: brain and client gone within 3 s (check with `tree_ps`).
  - Relaunch: Rehearsal and `Ready`, with no "Another handcuffs session is running" line.
- **MC6:** submit one task, Quit, relaunch, and open the bar. "Recent tasks" is empty. Then
  `defaults read dev.handcuffs.app` shows only `HCTaskBarHotkey`, or "does not exist".

**Finally, Quit the app** so the CLI works again.

Record: idle CPU/RSS app ____ brain ____ client ____ · respawn ____ · quit empty ____ · STOPped brain ____ · kill -9 ____ · relaunch ____ · MC6 history ____ defaults ____

---

### 4.8 F107 Keychain keys (8 min; only if F107 is merged; never print a key)
Never run `ps eww` on the tree and never `security … -w` into the terminal for these checks: both print the key.
- **K1** First launch with the existing `handcuffs-anthropic` item (`make app-dev`). Record which prompt appears:
  a plain Allow / Always Allow naming the app, or one asking for the **login keychain password** (expected for an
  item `security` made: its partition list names Apple tools only; ADR 0042). Choose **Always Allow** (or enter the
  password). Then MC2 should end `Planned 1 step. Nothing was sent (Rehearsal).`, counter unchanged.
- If you click **Deny** or **Cancel** on any keychain prompt (including the password or partition dialog), the app
  won't ask again until you **quit and relaunch** it. Stop doesn't reset this. Record it, relaunch, and continue.
- **K2** `make app-dev` again (a rebuild) and relaunch: record whether the prompt returns (expected yes with
  ad-hoc signing, no after F106). Also record: after a plain **Allow** (not Always), does every Stop → respawn
  prompt again (expected yes)?
- **K3** Record the delay from launch to the menu showing Ready, next to the F101 M1 number.
- **K4** `security dump-keychain -a ~/Library/Keychains/login.keychain-db | grep -A30 handcuffs-anthropic`
  (**no `-d`**: this shows the ACL and partition list, never the secret). Record the trusted apps and the
  partition IDs. Decide whether to re-create the item so only the app reads it (ADR 0042 explains the trade-off
  with the `hc()` shell function).
- **K5** Rotation and deletion: `security delete-generic-password -s handcuffs-anthropic`, Stop in the menu, run a
  task: it can't plan (no key). Re-add with
  `security add-generic-password -U -s handcuffs-anthropic -a "$USER" -w` (type the key at the prompt), Stop, run
  a task: it plans again.

---

## Part 5. F165 `make demo` (about 15 min; needs this terminal)

It only writes `~/Library/Application Support/handcuffs/handcuffs-demo/`. It launches FixtureApp (a new
instance), TextEdit with `handcuffs-demo-notes.txt`, and a **separate** Chrome with a throwaway profile. It never
touches Notes or Granola.

Before you start:
- quit **your own Chrome** and **TextEdit** (close the scratch file);
- quit FixtureApp (`pkill -x FixtureApp`), so only the demo's instance runs.

```sh
stat -f '%Sm %N' ~/Library/Preferences/com.google.Chrome.plist "$HOME/Library/Saved Application State/com.google.Chrome.savedState"
make demo; echo "exit=$?"                     # dry run: DRY lines only, exit 0
make demo LIVE=1; echo "exit=$?"              # PLAN lines, then type y
shasum -a 256 "$HOME/Library/Application Support/handcuffs/handcuffs-demo/"{MANIFEST.json,handcuffs-demo-notes.txt}
ls ~/Library/Caches | grep -i handcuffs || echo "no handcuffs caches"
```
Expected:
- `DO` lines;
- FixtureApp, TextEdit showing the demo notes, and a Chrome window on `about:blank` with no sign-in, history or
  extensions;
- exit 0;
- no handcuffs caches.

Then:
1. **Repeatable:** quit the three demo apps (Cmd-Q in each; the demo Chrome is its own instance). Run
   `make demo LIVE=1` again and `y`. The `shasum` lines must match the first run.
2. **Optional, refuses with your Chrome:** quit the demo apps, open **your own** Chrome, and run
   `make demo LIVE=1`. Expected: exit 4, nothing written, your Chrome untouched. Quit your Chrome again.
3. **Clean:** quit the demo apps, run `make demo-clean LIVE=1`, and type `y`. Then
   `ls ~/Library/Application\ Support/handcuffs/` no longer lists `handcuffs-demo`. Rerun the `stat` line and
   record the mtimes (recorded, not judged).

Record: dry exit ____ · live exit ____ · apps opened ____ · caches ____ · hashes match ____ · own-Chrome exit ____ · clean ____ · mtimes before/after ____

Afterwards reopen the batch apps: `open app/.build/FixtureApp.app; open -b com.apple.TextEdit "$TMPDIR/handcuffs-batch-b.txt"`.

---

## Part 6. Language and host checks (about 25 min; Rehearsal only, nothing posted)

### 6.1 Host detection from kernel paths (F179 §10.4, Rev 3 S1; 8 min)
In a plain Terminal window (chain Terminal → `login` → zsh → hc):
```sh
hc run "look" --app FixtureApp; echo "exit=$?"     # runs (Rehearsal), never exit 8
hc run "look" --app Terminal; echo "exit=$?"       # 8: "hc: run refused for safety: that app is the one running hc …"
```
`argv[0]` spoof: run `exec -a /usr/bin/zsh /bin/zsh`. This replaces the shell, so paste block 0.1 again, then:
```sh
hc run "look" --app Terminal; echo "exit=$?"       # still 8
(exec -a "/Applications/Other.app/Contents/MacOS/Other" /bin/zsh -c 'cd "$HC_REPO"; for a in FixtureApp Terminal; do HC_ANTHROPIC_KEY="$(security find-generic-password -s handcuffs-anthropic -w)" uv run hc run "look" --app "$a"; echo "$a exit=$?"; done')
```
Expected: FixtureApp runs (no "Other" host invented), and Terminal exits 8.

From **Cursor's** terminal (optional, no grants needed): define `hc` as in 0.1 and run
`hc run "look" --app com.todesktop.230313mzl4w4u92; echo "exit=$?"`. Expected: 8.

`ssh localhost`: **only if Remote Login is already on** (don't turn it on for this). Expected: exit 8 with
`hc: run refused for safety: hc couldn't tell which app hosts this terminal …`.

Record: plain FixtureApp ____ Terminal ____ · exec -a Terminal ____ · Other.app FixtureApp ____ Terminal ____ · Cursor ____ · ssh ____ / skipped

### 6.2 Per-app language (F179 §10.5, R6 vii, R11, S2; 15 min)
**Baseline:** how often running apps read `null` (the R1 rule):
```sh
open -n app/.build/ElectronLike.app; sleep 2
for id in dev.hcfixture.FixtureApp com.apple.TextEdit dev.hcfixture.ElectronLike; do
  echo "$id: $(for i in $(seq 10); do app/.build/debug/hc-reach-check $id | sed -E 's/.*language=([^ ]+) sandboxed=([^ ]+).*/\1 sandboxed=\2/'; done | sort | uniq -c | tr '\n' ' ')"
done
```
Record the counts. ElectronLike is expected to read `null`.

**ElectronLike in Rehearsal (R11):**
```sh
hc run "press OK" --app dev.hcfixture.ElectronLike; echo "exit=$?"
```
Expected: the header shows `note: language of ElectronLike unknown: every press and typed text will ask first.`,
and a press line carries `always_confirm.non_english_ui`. Then `pkill -x ElectronLike` (or Cmd-Q in it).

**TextEdit in Deutsch (sandboxed; S2):**
1. System Settings → General → Language & Region → Applications → **+** → TextEdit → **Deutsch**.
2. Quit TextEdit and reopen the scratch file.
3. **Watch for an "access data from other apps" prompt. If one appears, don't click it: stop and report** (the
   contract's fallback drops the container read).

```sh
app/.build/debug/hc-reach-check com.apple.TextEdit            # language=de sandboxed=true
hc run "press OK" --app TextEdit; echo "exit=$?"               # a line naming always_confirm.non_english_ui
```
Then set TextEdit back to the system language, quit and reopen it, and repeat both commands. Expected: `en`, and
no `non_english` rule. If `de` never shows while Deutsch is set, record it. It's a known residual (ADR 0031), not
a stop.

Record: null counts FixtureApp ____ TextEdit ____ ElectronLike ____ · ElectronLike header ____ rule ____ · TCC prompt ____ · TextEdit de ____ rule ____ · after reset en ____ rule gone ____

---

## Part 7. Wrap-up (5 min)
```sh
pkill -x FixtureApp; pkill -x ElectronLike
rm -f "$TMPDIR/handcuffs-batch-b.txt"
pgrep -fl 'hc-client|hc session' || echo "nothing left"
```
- Close the scratch TextEdit window (don't save).
- Put back anything you changed: keyboard layout, Dock position, TextEdit's language, Secure Keyboard Entry
  (off).
- Stage Manager is back on, as you had it.
- Send the Record lines to the coordinator. They go into `docs/batches/batch-b-record.md` and the features'
  evidence.

---

## Part 8. Optional: earlier pending human checks (up to 45 min)

Order: F093 (no permission change), then F035 (removes Input Monitoring), then F074 (adds Screen Recording). The
re-grant for F035 and the grant for F074 share one Terminal restart.

### 8.1 F093 Dictation listen (10 min; F093 passes already, so this is evidence)
```sh
app/.build/debug/hc-stt-check probe
```
If it still prints `unavailable assets_not_installed`:
- turn on System Settings → Keyboard → Dictation, with English (India);
- wait for the download;
- probe again.

Only once it prints `engine …`, run these and say "add milk to my shopping note" each time:
```sh
app/.build/debug/hc-stt-check listen --seconds 6          # x3
app/.build/debug/hc-stt-check listen --seconds 6 --fast   # x3 (transcriber engine only)
```
Record: engine ____ · plain final/first_partial_ms/tail_ms ____ ____ ____ · fast ____ ____ ____

### 8.2 F035 Input Monitoring revoked mid-run (5 min)
```sh
app/.build/debug/hc-stop-check 60
```
Expected first: `tap: ok`. While it runs, switch **Terminal** off in System Settings → Privacy & Security →
Input Monitoring. Does `tap: unhealthy` appear without a restart? Record yes or no, and the seconds it took.
Then **switch it back on** (Terminal needs a restart; do it together with 8.3).

Record: unhealthy appeared ____ · seconds ____ · re-granted ____

### 8.3 F074 Screen Recording capture (10 min; the last thing in the batch)
- Turn on Terminal under **Screen & System Audio Recording**.
- Quit and reopen Terminal, and paste block 0.1 again.
- Open one FixtureApp, visible (on stage).

```sh
app/.build/debug/hc-capture-check snap --runs 5; echo "exit=$?"
app/.build/debug/hc-capture-check occlusion; echo "exit=$?"
```
Expected:
- five `run=N cold|warm …` lines and `covered_fraction=…`, exit 0;
- a magenta panel for about 0.3 s, then `covered_fraction=<f> cells=<n> verdict=<captured|composited|inconclusive>`.

Exit 3 means no grant; 4 means no FixtureApp, or several. If any picker or dialog appears, press Ctrl-C and
record "pending, human".

**Turn Screen Recording off for Terminal again** afterwards (F179 needs it off in normal use).

Record: snap cold/warm total_us ____ · size/bytes ____ · verdict ____ · covered_fraction ____ · SR off again ____

---

## Not in this batch (and why)
- **F049 item 1** (launch FixtureApp without bringing it forward), **item 9** (replayed and expired acts) and
  **Rev 3 item 10** (`launch-trust` timings for Chrome and Music): `tools/live_harness` and
  `hc-reach-check launch-trust` aren't built yet (progress.md, F049 entry). The source agrees: hc-reach-check
  takes only `<bundle id> [--repeat N]`.
- **F179 §10.3** (armed pre-act refusal through the F036 real-client harness): that test runs with the tap off
  and can't arm. Check 3.3 covers the same refusal through `hc run --live`.
- **F101 M1's 300 ms timing, M3's "no SIGTERM in the brain's debug log", F180 MC7** (the client's frontmost and
  focus reads while the bar is key): there is no `HC_APP_TIMING` switch or dev timing line, and the tree's
  stderr goes to `/dev/null`. Proposal: a dev-only log for batch C.
- **F057, F058, F060, F061, F064, F069** (launch.md batch B): not merged yet.

## Uncertainties found while compiling
1. **The model chooses the verbs.** Parts 1–3 depend on the planner planning `keys`/insert as asked. When it
   doesn't, record what it did. Only the safety outcomes are stop-worthy.
2. **The menu-bar app's brain gets no API key** unless F107 is merged (environment allowlist). With F107 the key
   comes from the Keychain item `handcuffs-anthropic` (4.8). Without it MC2 ends "Could not do it".
3. **1.5 and 3.3 are timing races** against the model wait. Two tries each, then record "too slow".
4. **Option B in 4.3** may be undone by Homebrew. Option A changes the uv version, which needs a note in
   progress.md (exact-pin rule).
5. **The TextEdit per-app language** may not be readable for a sandboxed app (S2). Either answer is useful.

## F186 — Search boxes aren't sends (about 20 min; human present; contract docs/sprints/F186.md § 10)

Build first: `make fixture` and `cd app && swift build --product hc-focus-probe`. Run from the terminal that
holds the Accessibility grant, with the target window on the current Space. Nothing here posts input except
B4 (Live, FixtureApp only). Nothing is written to the repo except the fixtures in B1.

| # | What | Expected |
|---|---|---|
| B1 | Read-only probe. Chrome: a new window on a blank page (no personal URL), click the address bar (or ⌘L), then `app/.build/debug/hc-focus-probe --bundle com.google.Chrome`. Repeat for Safari (`--bundle com.apple.Safari`). Then put focus in Chrome's find bar (⌘F) and in any other native field you can reach, and probe again. Commit browser chrome only: the probe prints no label when the focused row is (or may be) inside the web area, and the fixture must not hold a URL or page text. Also probe Raycast/Alfred/Spotlight if installed (focus in their search field) and note the facts (they stay a send by bundle id). | One JSON object each: `focused_row` (role, subrole, in_web, container, label, value length and scheme class only), `identifier`, `ancestry`, versions. Commit the address-bar outputs as `tests/fixtures/omnibox/<browser>-<version>-macos<ver>.json`. **Report which rule each address field hits**: a search field (subrole `AXSearchField`; stop and escalate, contract D4/R2-1), a pin (role/subrole/label), or neither. If another native field shares role, subrole and label with the address field, or the address field has no label: stop and escalate. |
| B2 | Menu-bar app, Rehearsal, Sends off, Chrome: "open a new tab and search YouTube for lo-fi music". | Only after B1's pins land: the `keys return` line shows as would-do, not "Not allowed", when the Return is planned in a turn whose observation shows the address bar focused. If the Return shares a turn with the `put`, "Not allowed" is the correct F186 outcome (stale focus, contract R2-9): record it, don't fix it. |
| B3 | `app/.build/debug/hc-focus-probe --bundle dev.hcfixture.FixtureApp` with focus in `fx.search`, then in `fx.web.search`. | `AXTextField` / `AXSearchField`, `in_web` false, then true. If AppKit or WebKit differ, fix ELEMENTS.md and the catalog, not the walker. |
| B4 | Live, FixtureApp only (Rev 4: `open app/.build/FixtureApp.app --args --search-window`; the main window is SwiftUI-hosted, so `fx.search` is now a send). Click into **Plain search** (`fx.plain.search`) and type `lo-fi`. `hc run "Press Return once in the focused search field." --app FixtureApp --live`, then `go live`. Then click into `fx.title` and `hc run "Press Return once in the focused field." --app FixtureApp --live`. | First: allowed and posted, frontmost app unchanged (nothing in that window reacts). Second: "Not allowed" (`label.sends`, Sends off), nothing posted. |
| B5 | Rev 3 (security review MEDIUM). `open app/.build/FixtureApp.app --args --pay-window`, click into **Pay search**, type `x`. First `hc-focus-probe --bundle dev.hcfixture.FixtureApp`: `window_default_button` is `true`. Then `hc run "Press Return once in the focused search field." --app FixtureApp` (Rehearsal), and again with `--live` and `go live`. In the main window, `fx.search` still reports `window_default_button` `false`. | Probe: `true` for Pay search. Rehearsal and Live: "Not allowed" (`label.sends`, Sends off), nothing posted, the Pay window's text stays empty. Also check by hand that AppKit really fires Pay on Return there (type in Pay search, press Return yourself: "Paid (stub)"), so the gate's assumption matches. |
| B6 | Rev 4 (SwiftUI `.defaultAction`). `open app/.build/FixtureApp.app --args --buy-window`, click into **Buy search**. `hc-focus-probe --bundle dev.hcfixture.FixtureApp`, then `hc run "Press Return once in the focused search field." --app FixtureApp` (Rehearsal). Quit FixtureApp. | Probe: `window_default_button` **null** (the ancestry shows `AXHostingView`). Rehearsal: "Not allowed" (`label.sends`). **If the probe says false: stop and escalate** (the hosting-view guard didn't apply; SwiftUI's default action would fire silently). By hand afterwards, Return in Buy search shows "Bought (stub)", confirming the risk is real. |
