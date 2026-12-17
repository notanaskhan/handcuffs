# Human batch A: checklist

Source: `docs/launch.md` §4 (batch A) and §0 (L1–L16). Items: F029, F030, F074, F065, F093, F052 (part A) and the
decisions to confirm. Compiled 2026-12-17 from main @ 440e00a and branch `f052` @ 2526db2. Every command, flag,
exit code and output line below was checked against the source (paths cited per check). Where the source
disagrees with a note in `features.json` or a sprint contract, the source wins and the difference is flagged
with **(source differs)**.

Total time is about 1.5–2 h. The order keeps permission changes to a minimum (only Terminal.app gets new
grants, so Cursor and this Claude Code session never need a relaunch). Read-only checks come first and checks
that take focus come last.

---

## Safety stop (read this first)

- If anything unexpected happens (a window you didn't expect moves, text appears anywhere, or a system dialog
  pops up), press **Ctrl-C** in the terminal that's running the tool. Double-Esc is the client's stop
  gesture, so press it too if a client is running. Don't click any system dialog. Record "pending, human"
  for that item and move on.
- Nothing in batch A types into or clicks any real app. The only things that act are these:
  - `hc run` is **Rehearsal only**. It plans and posts nothing, and `--live` is refused with exit 13.
  - `hc-ax-probe-check --write` sets one accessibility flag on the self-made `ElectronLike.app` fixture.
  - `hc-bring-check --live --probe` brings the self-made FixtureApp forward and returns focus to your
    terminal.
  - `hc-capture-check occlusion` shows its own magenta panel for about 0.3 s.
- No Live action outside FixtureApp, ElectronLike or `handcuffs-*` throwaway targets.

## Prerequisites (launch.md §4, before every batch)

- [ ] The host editor (Cursor, which shows up as "Grok Build") is **not full-screen**. Terminal.app is not
      full-screen either.
- [ ] FixtureApp is **on the current Space** (you open it in step 0.3).
- [ ] **Stage Manager is off**, or you activate each target once by clicking it, which visibly takes focus.
      Record which: Stage Manager ____ (on / off).
- [ ] No Live actions outside FixtureApp / ElectronLike / `handcuffs-*` targets.
- [ ] Only **one** FixtureApp instance runs at a time. `hc-capture-check`, `hc-bring-check` and
      `hc-ax-probe-check` all exit 4 on "more than one fixture app running".
- Permission state when this was written (from a `hc-stt-check probe` run in Cursor): Cursor has
  Microphone and Accessibility. Screen Recording for Cursor is unknown. Terminal.app's grants are unknown.

## 0. Environment and build (about 10 min, read-only)

**0.1 CLI entry.** Run every command from the repo root unless a step says otherwise. Set up the `hc`
function once per terminal tab. It works in zsh and bash.

```sh
cd /Users/anaskhan/Documents/handcuffs
hc() { uv run --project /Users/anaskhan/Documents/handcuffs hc "$@"; }
hc --version
```
Expected: `hc 0.0.0 (handcuffs) — commands: observe, run (Rehearsal: nothing is posted), check`, exit 0.

If that fails with `ModuleNotFoundError: No module named 'hc'`, the iCloud-hidden `.pth` file is the cause.
It's hidden right now, so this is likely. Use one of these two fixes:

```sh
chflags nohidden .venv/lib/python3.14/site-packages/*.pth     # fix A (uv may hide it again on the next sync)
# or fix B, which needs no uv:
hc() { PYTHONPATH=/Users/anaskhan/Documents/handcuffs/brain /Users/anaskhan/Documents/handcuffs/.venv/bin/hc "$@"; }
```
**(source differs)** Don't use `PYTHONPATH=brain .venv/bin/python -m hc.cli`. `hc.cli` is a package with no
`__main__.py`, so it fails with "No module named hc.cli.__main__". The working form is fix B above, which was
verified with `--version`.

**0.2 Build.**
```sh
make test; echo $?          # builds every Swift product (hc-client and all hc-*-check tools); expect 0
make fixture                # app/.build/FixtureApp.app (bundle id dev.hcfixture.FixtureApp)
make fixture-electron-like  # app/.build/ElectronLike.app (bundle id dev.hcfixture.ElectronLike)
(cd /Users/anaskhan/Documents/handcuffs/.claude/worktrees/agent-afdb21a61b1ff9659/app && swift build --product hc-bring-check)
```
`make test` must be green. If it's red, stop: batch A runs on a green tree.

**0.3 Open FixtureApp** on the current Space: `open app/.build/FixtureApp.app`. Then click back into Cursor.
FixtureApp stays open behind it, not minimized and not hidden.

Record: make test exit ____ · Stage Manager ____ · FixtureApp opened at ____ (time)

---

## Part 1: read-only, from Cursor's terminal (no focus taken)

### 1. F093 `hc-stt-check` (about 5 min; skip listen if assets are missing)
Source: `app/Sources/hc-stt-check/{main,SttCheckArgs}.swift`, contract `docs/sprints/F093.md` "Manual check
tool". F093 is already `passes: true`. These numbers are evidence, not a gate.

```sh
app/.build/debug/hc-stt-check probe
```
Expected now:
```
microphone granted
transcriber available=true locale=en_IN assets=supported
dictation locale=en_IN assets=supported
unavailable assets_not_installed
```
`assets=supported` means downloadable but **not installed**. The tool never downloads models, by design.

**Installing the speech assets (uncertain, try once).** Apple says the SpeechAnalyzer models are "downloaded
from Apple's servers and managed by the system", and DictationTranscriber "uses the same speech-to-text
machine learning models as system dictation". The one System Settings route is **System Settings → Keyboard
→ Dictation → On**, with the language set to English (India) (your locale is `en_IN`). Wait for the download
to finish, then re-run `probe`.
- If `probe` now prints `engine transcriber en_IN` or `engine dictation en_IN`, continue below.
- If it still prints `unavailable assets_not_installed`, record that and **skip the listen runs**. F093's
  listen numbers stay "pending, human" (installing assets isn't done by us, contract step 5).
- Turning Dictation on is your system-setting choice. Turn it back off afterwards if you like.

If assets are installed (each run listens for 6 s; say "add milk to my shopping note"):
```sh
app/.build/debug/hc-stt-check listen --seconds 6          # x3 (run 1 = cold)
app/.build/debug/hc-stt-check listen --seconds 6 --fast   # x3 (only on the transcriber engine, else exit 2 "--fast needs the transcriber engine")
```
Expected: `engine <kind> <locale>; speak now for 6 s`, then `status …`, `partial <ms> <text>` lines, one
`final <ms> <text>`, then `span outcome=final_sent start_ms=… first_partial_ms=… tail_ms=… audio_ms=…
partials=… dropped=… ignored=…`, and exit 0.
- `microphone not granted` → exit 3.
- `unavailable <reason>` → exit 4.
- Optional on-device proof: turn Wi-Fi off and repeat one plain run. It must still transcribe.

Record:
- probe engine/assets: ____
- plain runs (final text / first_partial_ms / tail_ms): 1 ____ 2 ____ 3 ____
- --fast runs: 1 ____ 2 ____ 3 ____
- Wi-Fi off run: ____ / skipped

### 2. F029 `hc observe`, visible FixtureApp (about 3 min)
Source: `brain/hc/cli/observe_cmd.py`, `brain/hc/session/observe_once.py`, `observe_text.py`,
`brain/hc/observe/table.py`.

```sh
hc observe --app FixtureApp; echo "exit=$?"
hc observe --app dev.hcfixture.FixtureApp; echo "exit=$?"
```
Expected:
- exit 0;
- a fenced `screen` block with FixtureApp's controls (Increment, counter, Title, Password, Size, Notes …);
- the Password row reads `<ref>  secure  (redacted)  …` with no value;
- the last line is `walk <N> ms (client) · observe <N> ms · transport <N> ms`, and **walk must be < 300 ms**.

Record: exit ____ · table fenced ____ (y/n) · Password redacted ____ (y/n) · walk ____ ms · observe ____ ms ·
transport ____ ms

### 3. Reach.check latency, via F052 dry run, P2 (about 2 min; activates nothing)
**(source differs)** `hc observe` doesn't print the Reach.check time. The only tool that prints it is
`hc-bring-check` on branch `f052`. Its dry run is read-only, so it also counts as F052 step P2.

```sh
cd /Users/anaskhan/Documents/handcuffs/.claude/worktrees/agent-afdb21a61b1ff9659/app
swift run hc-bring-check; echo "exit=$?"
swift run hc-bring-check; echo "exit=$?"      # second run = warm
cd /Users/anaskhan/Documents/handcuffs
```
Expected:
- `reach ok check_us=<N>` (target **< 20 ms**, so N < 20000);
- `home com.todesktop.230313mzl4w4u92` (Cursor);
- `already reachable: no bring-forward needed` (or `would bring … forward` if FixtureApp is `off_stage`);
- `dry run: nothing activated …`, exit 0. Nothing comes forward.
- Exit 3 means Accessibility isn't granted. Exit 4 means FixtureApp isn't running or more than one is.

Record: reach ____ · check_us run1 ____ run2 ____ · home ____

### 4. F029 concurrent run and Ctrl-C (about 5 min)
**Concurrent → exit 7.** Two observes started together. One should be refused with exit 7 and
`hc: another brain is already running …`. This is a timing race, so repeat up to 3 times.
```sh
for i in 1 2; do (hc observe --app FixtureApp >/dev/null 2>"$TMPDIR/hc-obs-$i.err"; echo "run $i exit $?") & done; wait
cat "$TMPDIR"/hc-obs-*.err; rm -f "$TMPDIR"/hc-obs-*.err
```
If both runs always exit 0 because they're too fast to overlap, use the slower `hc run` from check 6 in one
tab and `hc observe --app FixtureApp` in another tab while it waits for the model.

**Ctrl-C mid-run → exit 130.** Run `hc observe --app FixtureApp; echo "exit=$?"` and press Ctrl-C at once.
Expected: `hc: interrupted.`, exit 130. An observe takes about 100 ms, so it may finish first. If it does,
record "too fast" and rely on the `hc run` Ctrl-C in check 6, which uses the same `cli/link.py` signal
path. After either one, check the cleanup:
```sh
pgrep -fl hc-client || echo "no hc-client left"
ls -A "$HOME/Library/Application Support/handcuffs/run"   # expect empty
```
Record: concurrent exit codes ____ / ____ (tries ____) · Ctrl-C exit ____ (or too fast) · hc-client left
____ · run dir empty ____

### 5. F029 reach lines: minimized / full screen / other Space / Stage Manager (about 10 min)
Each case: arrange FixtureApp as stated, run `hc observe --app FixtureApp; echo "exit=$?"` from Cursor,
then put FixtureApp back (visible, current Space). Expected exit is **4** with one fixed line
(`observe_text.py` `_REACH`):

| Case | Expected line |
|---|---|
| Minimized (yellow button) | `FixtureApp's window is minimized.` |
| Full screen (green button; record n/a if it has none) | `FixtureApp is in full screen on its own Space.` |
| Moved to another Space (Mission Control) | `FixtureApp isn't reachable right now (another Space, minimized, or several instances).` or `FixtureApp's window isn't showing right now.` (F026: `off_stage` may also label another Space; the 2026-12-17 partial check saw the second line) |
| Stage Manager **on**, FixtureApp in the strip, not on stage | `FixtureApp's window isn't showing right now.` |
| FixtureApp quit | `FixtureApp is not running.` |

Turning Stage Manager on or off is your setting change. Put it back the way you found it.

Record: minimized ____ · fullscreen ____ · other Space ____ · Stage Manager strip ____ · not running ____

---

## Part 2: F030 Rehearsal smoke run from Cursor (about 15 min)
Source: `brain/hc/cli/run_cmd.py`, `brain/hc/session/run_text.py`, `session.py`, `planner_route.py`,
`brain/hc/providers/routing_config.py`. Rehearsal only. A cloud planner gets the task text and FixtureApp's
element text, and that is what the disclosure line says.

**6.0 Before the routing file exists → exit 9.** Right now `~/Library/Application Support/handcuffs/` is
empty.
```sh
hc run "check the title" --app FixtureApp; echo "exit=$?"
```
Expected: `hc: no routing config: create … with a [planner] job` (scrubbed), exit 9.

**6.1 Create the routing file.** The key goes in the environment only, never in a file. Use a current model
id you choose.
```sh
cat > "$HOME/Library/Application Support/handcuffs/routing.toml" <<'EOF'
[planner]
provider = "anthropic"
model = "<model id>"
EOF
chmod 600 "$HOME/Library/Application Support/handcuffs/routing.toml"
read -rs HC_ANTHROPIC_KEY && export HC_ANTHROPIC_KEY    # paste the key; it is not echoed or kept in history
```
Another provider works too (`gemini`, `openai`, `openrouter`, or local `ollama` / `lmstudio` / `vllm`). The
key env is `HC_<PROVIDER>_KEY`. A local provider prints no cloud disclosure line.

**6.2 Main run.** The canary word must never reach the timing log.
```sh
hc run "Read the Title field. CANARYZEBRA" --app FixtureApp; echo "exit=$?"
grep -c CANARYZEBRA ~/Library/Logs/handcuffs/timing-*.jsonl    # expect 0 in every file
tail -n 20 ~/Library/Logs/handcuffs/timing-$(date +%Y%m%d).jsonl
```
Expected:
- The first line is the header, printed only after every start check: `hc run · Rehearsal: nothing is posted · [cli · FixtureApp]`.
- **(source differs)** The label shows the agent *name* `cli`. The id `agt_cli` (the F030 notes write
  `[agt_cli · FixtureApp]`) appears in the timing log.
- A cloud planner adds a disclosure line: `models: planner: cloud (anthropic)…. Sent to api.anthropic.com: your
  task text and the app's element text (labels and values; no screenshots).`
- Every event line carries `[cli · FixtureApp]`.
- Nothing is typed or clicked in FixtureApp (zero acts), and the run ends with exit 0.
- Every timing line has `"agent":"agt_cli"` and `"app"`.

**6.3 Refusals** (each run posts nothing):
```sh
hc run "x" --app FixtureApp --live; echo "exit=$?"                       # 13: "hc: --live isn't available yet; …"
hc run "x" --app com.todesktop.230313mzl4w4u92; echo "exit=$?"          # 8: "hc: run refused for safety: that app is the one running hc …" (Cursor = host)
mv "$HOME/Library/Application Support/handcuffs/routing.toml"{,.off}
hc run "x" --app FixtureApp; echo "exit=$?"                              # 9
mv "$HOME/Library/Application Support/handcuffs/routing.toml"{.off,}
```
Exit 8 for self-targeting is checked *after* the routing file loads, so the file must be in place for that
run.

**6.4 Model-dependent gate lines.** These depend on what the model plans, so record what you see:
```sh
hc run "Press Tab, then press Space." --app FixtureApp; echo "exit=$?"
hc run "Click the element with ref e999." --app FixtureApp; echo "exit=$?"
```
Expected:
- The first run's second keys step (`space` after `tab`) is **denied**, because Sends is off in `CLI_RUN_PROFILE`.
- The second run's unknown/unshown ref is refused as **`deny.unknown_ref`** before the gate.
- If the model doesn't plan those lines, record "not exercised". Both are covered offline.

**6.5 Ctrl-C mid-turn.** Start `hc run "Read every field and summarise it" --app FixtureApp; echo "exit=$?"`
and press Ctrl-C while it waits for the model. Expected: `hc: interrupted.`, exit 130. Then run the check 4
cleanup commands (no hc-client left, run dir empty).

**6.6 Unknown host (ssh/tmux) → exit 8.** tmux isn't installed and ssh needs Remote Login, so both are
optional; don't install or enable anything for this. A stand-in for "no app in the parent chain" is a
detached shell:
```sh
( sleep 1; hc run "x" --app FixtureApp > "$TMPDIR/hc-detached.out" 2>&1; echo "exit=$?" >> "$TMPDIR/hc-detached.out" ) & disown
sleep 6; cat "$TMPDIR/hc-detached.out"; rm -f "$TMPDIR/hc-detached.out"
```
Expected: `hc: run refused for safety: hc couldn't tell which app hosts this terminal (ssh, tmux or an unknown
host) …`, exit 8. This is unverified: if the detached chain still reaches Cursor's `.app`, it exits 0 or 9.
Record what happens.

Record (Cursor):
- 6.0 exit ____
- 6.2 header ok ____ · disclosure ____ · `[cli · FixtureApp]` on every line ____ · zero acts ____ · exit ____ · canary count ____
- 6.3 --live ____ · self ____ · no routing ____
- 6.4 keys-step denied ____ / not exercised · deny.unknown_ref ____ / not exercised
- 6.5 Ctrl-C exit ____ · cleanup ____
- 6.6 exit ____

---

## Part 3: Terminal.app (the one permission round; about 15 min)
All new grants go to **Terminal.app**, so Cursor (and Claude Code inside it) never needs a relaunch.

### 7. F029 Accessibility off → exit 3 (about 3 min)
Make sure Terminal is **off** in System Settings → Privacy & Security → Accessibility (switch it off if
it's on). In Terminal:
```sh
cd /Users/anaskhan/Documents/handcuffs
hc() { uv run --project /Users/anaskhan/Documents/handcuffs hc "$@"; }
hc observe --app FixtureApp; echo "exit=$?"
```
Expected: `hc: the client isn't allowed to use Accessibility. Open System Settings > Privacy & Security >
Accessibility, turn on the app you run hc from (your terminal or editor), then run hc again.`, exit 3. No
system prompt appears, because the client never prompts.

Record: exit ____ · message matches ____

### 8. Grant Terminal once (about 3 min)
In System Settings → Privacy & Security, turn on Terminal under **Accessibility** and **Screen & System Audio
Recording**. Then quit and reopen Terminal (macOS asks you to). In the new Terminal window, define the `hc`
function again (0.1).

### 9. F030 from Terminal (about 5 min)
In Terminal, with `HC_ANTHROPIC_KEY` exported again (`read -rs HC_ANTHROPIC_KEY && export HC_ANTHROPIC_KEY`):
```sh
hc run "Read the Title field. CANARYZEBRA" --app FixtureApp; echo "exit=$?"   # as 6.2, exit 0
hc run "x" --app Terminal; echo "exit=$?"                                      # 8: Terminal is the host
hc run "x" --app FixtureApp --live; echo "exit=$?"                             # 13
grep -c CANARYZEBRA ~/Library/Logs/handcuffs/timing-*.jsonl                    # 0
```
Record: run exit ____ · header/lines ok ____ · self-target exit ____ · --live exit ____ · canary ____

### 10. F074 capture (about 5 min; stop if any system dialog appears)
Source: `app/Sources/hc-capture-check/main.swift`. It only ever captures `dev.hcfixture.FixtureApp`, never
prompts, and prints numbers only. In Terminal, with exactly one FixtureApp open and visible:
```sh
app/.build/debug/hc-capture-check snap --runs 5; echo "exit=$?"
app/.build/debug/hc-capture-check occlusion; echo "exit=$?"
```
Expected from `snap`:
- five lines `run=N cold|warm <W>x<H> bytes=… quality=… list_us=… capture_us=… encode_us=… total_us=…`;
- then `covered_fraction=<f>`, about 0 when nothing covers FixtureApp;
- exit 0.

Expected from `occlusion`:
- a magenta panel covers the middle of FixtureApp for about 0.3 s;
- then `base: …`, `occluded: …`, and `covered_fraction=<f> cells=<n> verdict=<captured|composited|inconclusive>`;
- the verdict counts only when the covered fraction is > 0.3, otherwise it's forced to `inconclusive`.

**(source differs)** The contract's `snap --out`/`compare` procedure was replaced by the built-in `occlusion`
subcommand, as the F074 note says.

Exit codes:
- 3: `screen recording not granted`;
- 4: FixtureApp is not running, or more than one is;
- 5: capture refused.

If the Screen Recording picker or any other dialog appears, don't click it. Press Ctrl-C and record
"pending, human".

Record:
- snap cold total_us ____ · warm total_us ____ ____ ____ ____ · size ____ · bytes ____
- occlusion verdict ____ · covered_fraction ____ · cells ____ · base/occluded total_us ____ / ____

Afterwards you may turn Terminal's Screen Recording back off.

---

## Part 4: focus-stealing checks, last (from Cursor's terminal; about 15 min)
Don't touch the keyboard or mouse while a tool runs.

### 11. F065 ElectronLike fixture (contract Rev 3 item 8; about 8 min)
Source: `app/Sources/hc-ax-probe-check/main.swift`, `app/Sources/ElectronLikeFixture/main.swift`,
`app/Support/make-electron-like-app.sh`. Quit FixtureApp first so only the ElectronLike fixture is open. The
tool only targets `dev.hcfixture.ElectronLike`.
```sh
open -n app/.build/ElectronLike.app       # opens ON STAGE (takes focus once); then click back into Cursor
app/.build/debug/hc-ax-probe-check --write; echo "exit=$?"
osascript -e 'quit app id "dev.hcfixture.ElectronLike"'   # or Cmd-Q in the fixture
open -n app/.build/ElectronLike.app --args --inert         # click back into Cursor again
app/.build/debug/hc-ax-probe-check --write; echo "exit=$?"
osascript -e 'quit app id "dev.hcfixture.ElectronLike"'
```
The tool times t=2.5 and t=6.0 from the end of the t=0 observe (where the flag was set), and prints that
as `since_first` (fix-f065: timing them from the tool's start sampled before the probe's 2.5 s / 6.0 s on a
busy machine). Lines read `t=<s> since_first <s> reach … rows … capability … walk_us … truncated …`.
Expected for the responsive run:
- `mode write`;
- `t=0.0 reach ok rows <few> capability ax_partial walk_us …`, with `write true -> ok` printed around t=0;
- `t=2.5 … capability ax_rich` with rows grown (`ax_partial` here with `truncated true` means the walk was
  cut by its 250 ms budget: record walk_us);
- `t=6.0 …`;
- `held 1 kept 0`, then one `write false -> ok`, then `after release: held 0 kept 0`;
- exit 0.

Expected for the inert run:
- rows don't grow;
- `t=6.0 … capability opaque`, with the `false` sent at the verdict;
- `after release: held 0 kept 0`.

Other outcomes:
- `reach off_stage`, 0 rows: the fixture is in the Stage Manager strip. Click it once and re-run.
- `not trusted` → exit 3.
- If any dialog appears, Ctrl-C and record "pending, human".

Record:
- responsive: rows t0/t2.5/t6 ____/____/____ · capabilities ____ · writes (true/false codes) ____ · held/kept before/after ____
- inert: rows ____ · capability at 6.0 ____ · false sent ____ · held/kept after ____

### 12. F052 activation probe, part A, P1–P4 (about 3 min)
Source: branch `f052`, `app/Sources/hc-bring-check/main.swift` and `HCReach/ActivationProbe.swift`. Contract:
the worktree's `docs/sprints/F052.md` "Manual check, part A".

- **P1.** FixtureApp from main is open (re-open it with `open app/.build/FixtureApp.app` if you quit it in
  11), and you've clicked back into Cursor. It's on the current Space, behind Cursor, not minimized, not
  hidden.
  - The contract says `make fixture` "from the repo root". Main's `app/.build/FixtureApp.app` has the same
    bundle id, so don't build or open a second copy from the worktree. One instance only.
- **P2.** This is the dry run, already done in check 3. Re-run it if anything moved:
  ```sh
  cd /Users/anaskhan/Documents/handcuffs/.claude/worktrees/agent-afdb21a61b1ff9659/app
  swift run hc-bring-check; echo "exit=$?"
  ```
- **P3.** The live probe takes about 15 s, and FixtureApp comes forward up to 6 times. Hands off:
  ```sh
  swift run hc-bring-check --live --probe; echo "exit=$?"
  cd /Users/anaskhan/Documents/handcuffs
  ```
  Expected:
  - `reach … check_us=…`, `home com.todesktop.230313mzl4w4u92`;
  - `probe: from_source x3 then plain x3, about 15 s; don't touch the keyboard or mouse`;
  - six lines like `probe rung=from_source n=1 returned=true became_front=true front_ms=38 restored=true
    return_ms=41 late=false home=[ax=H ws=H win=H] front=[ax=T ws=T win=T] after=[ax=H ws=H win=H]`;
  - `verdict: from_source works | plain works | both work | neither works`, exit 0;
  - the verdict is prefixed `incomplete (<reason>); so far:` if the run stopped early, for example
    `user_switched` or `target_frontmost`.
- **P4.** Copy every `probe …` line and the `verdict:` line into the record below.

How to read H/T/O:
- `ax` is the AX focused app, `ws` is NSWorkspace's frontmost app, and `win` is the owner of the frontmost
  layer-0 window.
- `H` means home (Cursor), `T` the target (FixtureApp), `O` another app, and `-` unknown.
- The sources **agree** when all three letters in a bracket match. On `front=[…]` with `became_front=true`,
  all three should read T.

**Escalate (stop; F052's engine work waits; ADR 0024 gets amended):**
- the verdict is `neither works`;
- **any** line shows `restored=false`.

If focus doesn't come back to Cursor, click it yourself and record that.

Record:
- probe lines (paste): ____________________________________________
- verdict ____
- H/T/O agreement: home brackets all H ____ · front brackets all T when became_front ____ · after brackets all H ____ · any O or - ____
- escalate? ____ (y/n)

Finally, quit FixtureApp. Remove the routing file if you don't want it kept, and run `unset HC_ANTHROPIC_KEY`
in both terminals.

---

## Part 5: decisions to confirm (about 15–30 min; can be done any time)

### L16: decisions made by the main session that you may reverse
| Decision | What it says | Confirm / reverse |
|---|---|---|
| **ADR 0011** crash replay of key releases | When a client starts, it releases keys/buttons held by an earlier crashed **Live** session, even when the new session is Rehearsal. Constraints: releases only, Live-written ledger only, same pid and launch date, one visible stderr line, kill switch `--no-release-replay`. | ____ |
| **ADR 0017** Electron flag write in Rehearsal | Setting `AXManualAccessibility` (balanced `true`/`false`, only while the app is targeted, crash journal) is allowed in Rehearsal, because it's reversible and enables observation. It isn't gated as input. | ____ |
| **Secure Input ends Live** (progress 2026-12-17, F035) | While Secure Event Input is on (a password field is focused, or Secure Keyboard Entry), the double-Esc tap is blind. So the stop tap counts as unhealthy, and any Live session ends with `stop{permission_lost}`. Revisit when the menu-bar Stop ships (ADR 0020). | ____ |

### L1–L15: open launch questions (planner's proposed default in brackets)
- **L1** Replay vs the written non-goal → [you amend the brief; the planner amends spec §6 and adds replay stories]. Answer: ____
- **L2** First agent's name and character → [placeholder plus one swappable asset; decide before the demo recording F167]. Answer: ____
- **L3** Licence → [MIT or Apache-2.0; Contributor Covenant 3.0]. Answer: ____
- **L4** Bundling the brain → [python-build-standalone `20261215`, CPython 3.14, install-only, every Mach-O signed; a new dependency that needs your approval]. Answer: ____
- **L5** Update check → [opt-in during onboarding, off by default, notify only]. Answer: ____
- **L6** Crash reports → [local only, shown in full; Send opens a prefilled GitHub issue; off by default]. Answer: ____
- **L7** Launch bar → [≥ 10 testers, ≥ 80% finish install, onboarding and practice unaided with their own model; per-task pass rate reported, not gated]. Answer: ____
- **L8** Saving skills → [in memory for "again"; written to disk only on explicit Save; never in Private mode or for secure/credential steps]. Answer: ____
- **L9** Hero demo app → [TextEdit, with FixtureApp as fallback]. Answer: ____
- **L10** Stand-ins for blocked features → [ship F153–F156; F112/F113/F115/F104 after launch]. Answer: ____
- **L11** F090 bench gate → [F139's minimal offline `make bench` satisfies it; F099 stays deferred]. Answer: ____
- **L12** Beta before the Developer ID → [wait for the ID; if it's > 2 weeks late, self-signed beta for technical testers only]. Answer: ____
- **L13** Git history hygiene → [run F174; you choose a history rewrite or a squashed public snapshot]. Answer: ____
- **L14** Default cloud planner → [pick after the F071 Live runs (batch C); the README lists bring-your-own-key providers]. Answer: ____
- **L15** Sends and Spends at launch → [ship with both off and say so in the README; a confirm-gated Sends toggle comes after launch]. Answer: ____

---

## Uncertainties found while compiling
1. **Speech assets.** No documented System Settings route installs SpeechAnalyzer assets specifically. Turning
   Dictation on is a best guess. If `probe` still says `assets_not_installed`, F093's listen numbers stay
   pending. That doesn't block anything, because F093 already passes.
2. **Concurrent exit 7 and observe Ctrl-C are timing races.** Fallbacks are given in check 4.
3. **The detached-shell stand-in for ssh/tmux (6.6)** is unverified. tmux isn't installed. Don't install it or
   enable Remote Login just for this.
4. **Reach.check latency** is measured only by `hc-bring-check` on `f052` (`check_us`). `hc observe` doesn't
   report it.
5. **The FixtureApp full-screen case** assumes its window has a green full-screen button. If it doesn't,
   record n/a.

---

## Part 6: F035 stop-tap health (listen-only; posts nothing). About 15 min.

Added after F035 merged (2026-12-17). Run these from Cursor first, since TCC grants go to the app running the terminal. Contract: docs/sprints/F035.md, "Manual check".

```
cd /Users/anaskhan/Documents/handcuffs
swift run --package-path app hc-stop-check 60
```

1. **Tap works.** With Input Monitoring and Accessibility granted to the host app:
   - Expected: `tap: ok` and `capabilities: [stop_tap]`.
   - Focus any other app and press Esc twice within 1 s.
   - Expected: `stopped: double_esc (nothing is posted)`, and the Esc still reached that app.
   - Record: ____
2. **Secure input.** Turn on Terminal > Secure Keyboard Entry, or click into a password field.
   - Expected: `tap: unhealthy` with the secure-input text within 0.5 s.
   - Turn it off again. Expected: `tap: ok`.
   - Record: ____
3. **Revoke mid-run (new, from the evaluator).** While hc-stop-check is running, remove Input Monitoring for the host app in System Settings > Privacy & Security > Input Monitoring.
   - Does `tap: unhealthy` (noListenAccess) appear without restarting?
   - Record: yes / no, and seconds to appear: ____
4. **Revoked at start.** With the permission still removed, restart the host app and run again.
   - Expected: `tap: absent`, a refusal naming Input Monitoring and Accessibility, and exit 3.
   - **Re-grant afterwards.**
   - Record: ____
