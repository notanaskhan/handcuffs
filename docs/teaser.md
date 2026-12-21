# Teaser video plan ("coming soon", 30–45 s)

What this is: a short screen recording of what works **today on main**, posted as "coming soon". The human records
it. Everything shown is built; nothing here promises voice, replay ("again"), Live from the menu bar, or typing in
apps other than FixtureApp (undo isn't merged, so Live typing elsewhere is denied by design).

> **Status (2026-12-21): shots NOT yet verified.** The verification sitting stopped before any shot ran. While the
> menu-bar app is running it holds the one-brain lock, so every `hc run` exits 7 ("another brain is already
> running"). See "Verification log" at the end. Run each shot three times (pre-flight below) before recording.

## Pre-flight checklist
1. **Quit the menu-bar app** (handcuffs-dev, menu → Quit) for the CLI shots. Only one brain runs at a time; with
   the app up, `hc run` exits 7. Relaunch it only for the optional menu-bar shot (it may show a keychain prompt on
   launch: answer it before recording).
2. `make fixture` (FixtureApp must declare English, or every press is denied `label.unknown`). Check:
   `plutil -p app/.build/FixtureApp.app/Contents/Info.plist | grep -A1 CFBundleLocalizations` shows `"en"`.
3. `tools/teaser_reset.sh`: FixtureApp fresh (counter 0, Title empty, Notes seeded, Size Medium). Run it before
   every take.
4. If `hc` says `No module named hc`: `chflags -R nohidden .venv` (iCloud re-hides the `.pth`).
5. Key: never typed or shown on screen. Put this helper in the recording shell (the key goes only into the child's
   environment, inline, never printed):
   ```bash
   hc() { HC_ANTHROPIC_KEY="$(security find-generic-password -s handcuffs-anthropic -w)" uv run hc "$@"; }
   ```
   Don't run `set -x`, `env` or `history` on camera.
6. Display: **Stage Manager off**, **Do Not Disturb on**, desktop hidden (plain wallpaper, no desktop icons:
   Finder → Settings → uncheck items on desktop, or a single-colour wallpaper), Dock auto-hide on, menu-bar
   clutter hidden.
7. Terminal: a clean profile, dark background, font 20–22 pt (readable when the video is scaled to a phone),
   ~100×18 window, prompt shortened (e.g. `PS1='$ '`), `clear` before each take.
8. Do a warm-up run (any Rehearsal shot) so the first planner call isn't the slow one on camera.

## Window layout
- 1920×1080 (or 2560×1440 scaled) recording area, one display.
- **FixtureApp** left (its window is fixed at 900×700): Increment + counter, Title, Notes all visible.
- **Terminal** right, ~100 columns × 18 rows, not overlapping FixtureApp's top half (where Increment, the
  counter and Title sit). Terminal stays the **frontmost** app: the agent acts on FixtureApp behind it. That is
  the point of the video.
- The **cursor overlay** is drawn by the CLI's helper during Live acts (a disc in the agent colour, ~28 pt). It
  appears only over FixtureApp and only around each act. Keep the real pointer parked on the terminal so viewers
  don't confuse the two.

## Shot list (about 40 s total)

| # | Length | On screen | Type exactly | Viewer sees | Caption |
|---|---|---|---|---|---|
| 1 | 6 s | FixtureApp left, terminal right | `hc run "press Increment three times" --app FixtureApp` | Header `hc run · Rehearsal: nothing is posted`, the models line, then a `would do` line for each press. Counter stays 0 | **Rehearsal first. It shows what it would do.** |
| 2 | 9 s | same | `hc run "press Increment three times" --app FixtureApp --live`, then type `go live` at the prompt | Live header, the overlay cursor glides to Increment for each press, counter goes 0 → 3, terminal stays in front | **Live only when you say "go live".** |
| 3 | 9 s | same | `hc run "type hello from handcuffs into the Title field" --app FixtureApp --live`, then `go live` | Overlay jumps to Title, the text appears, a "done (checked)" style line. Your pointer and front app don't move | **It works behind your windows. Your pointer stays yours.** |
| 4 | 8 s | same | `hc run "quit FixtureApp" --app FixtureApp --live`, then `go live`, then answer `n` at the card | The terminal card: `action: keys cmd+q`, `why: quits an app`, `Approve? [y/N]` (30 s timeout). After `n`: declined, FixtureApp still open | **Risky steps ask first.** |
| 5 | 6 s | same | `hc run "press Increment twenty times" --app FixtureApp --live`, `go live`, then press **Esc Esc** after 2–3 presses | Counter climbs, then stops at once: `stopped`, exit 15 | **Esc Esc stops it. Instantly.** |
| end | 3 s | black card | — | — | **handcuffs: open-source, for macOS. Coming soon.** |

Run `tools/teaser_reset.sh` before shots 2, 4 and 5 (shot 3 can follow shot 2 without a reset; the counter then
reads 3, which is fine).

**Optional shot 6 (separate sitting, app relaunched, CLI not running):** the menu-bar app in Rehearsal. Click the
menu-bar icon so the menu shows "Rehearsal". Show the menu only; don't submit a task. In sitting 5 a bar task on
FixtureApp ended "Not allowed: click Increment" (old fixture without English). Caption: **Also in your menu
bar.** Not verified.

### Caption rules
- Short and literal. Only "handcuffs" as a product name; no model or vendor names in captions (the models line in
  the terminal is fine).
- No "voice", "say", "again/replay", "undo", "any app" or "Live from the menu bar". FixtureApp is the practice
  app: if a caption names it, call it "a practice app".
- No speed numbers unless timed in the verification log.

## Reset between takes
`tools/teaser_reset.sh` stops our own FixtureApp (matched by its full bundle path, never by name or index), waits
for it to exit, relaunches the same bundle with no flags, and waits 1 s for the window and web form. FixtureApp
keeps no state on disk, so the relaunch is its launch state. It touches no other app, posts no input and sends
no Apple Events. Checked: 1/1 run at 12:39 on 2026-12-21 (new pid, FixtureApp frontmost after launch).

## Verification log
How to verify (each shot 3/3 before recording): FixtureApp only, normal `hc run --live` path, `go live` typed
in the terminal. Record wall time from Return to the last line, and the counter / Title value after (read-only:
`hc observe --app FixtureApp | grep -E 'Counter|Title'` between runs, which needs the app quit too).

2026-12-21 sitting (agent, human hands off):
- `make fixture` rebuilt FixtureApp (bundle now lists `CFBundleLocalizations = [en]`); `tools/teaser_reset.sh`
  worked.
- Shot 1 (Rehearsal) exit 7 in 5 s: `hc: another brain is already running`, because the menu-bar app was running.
  Quitting the app was not allowed in this sitting, so **no CLI shot was run** (0/3 for shots 1–5).
- Shot 6 attempt: the bar hotkey was posted while the host terminal (Cursor), not FixtureApp, was frontmost. The
  timing log shows the bar's tree warming for Cursor (`warm cancelled`, then `stop`) and a respawn at 12:42:23.
  There was no planning or act span, so nothing was acted. Sitting stopped there. Lesson: confirm FixtureApp is
  frontmost right before the hotkey. The pty driver keeps the host terminal in front.
