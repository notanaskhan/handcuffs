# Live scenario harness (`hc-live`)

Runs real typed tasks against real apps in a macOS VM and checks the real end state, so merges are gated on
live results (docs/launch.md § V, ADR 0073), not only on offline fakes. CLI path first; the menu-bar app path
is designed below and not built yet.

**Never run live scenarios on your own Mac session.** The harness refuses: before it touches anything it
checks that the machine is a harness VM (below), and `hc run --harness-confirm` checks again on its own.

## What's where

| Path | What |
|---|---|
| `tests/live/scenarios/*.toml` | one scenario per file: task, start app, setup, end-state checks, timeout, tags, needs |
| `tools/hc-live` | the command (`uv run` with `PYTHONPATH=tools/live`) |
| `tools/live/hclive/` | the harness: scenario loader, setup steps, checkers, launcher, runner, classifier, budget, report |
| `brain/hc/cli/harness_vm.py` | `hc run --live --harness-confirm`: the typed "go live" phrase replaced by a VM attestation |
| `live-results/` (git-ignored) | one folder per session: `<scenario>/<attempt>/record.json`, screenshots, `report.md` |

Offline tests: `tests/unit/live/` (fakes for the environment, launcher, logs), `tests/unit/cli/test_harness_vm.py`
and `tests/e2e/test_run_cli_harness.py`. They run in `make test-brain`.

## The harness VM

Setup is in `docs/live/vm-setup.md` (written separately). What the harness itself needs inside the VM:

1. The marker, created once by an administrator. It is what makes the machine a harness VM:
   ```sh
   printf 'handcuffs live harness vm\n' | sudo tee /var/db/handcuffs-harness-vm >/dev/null
   sudo chown root:wheel /var/db/handcuffs-harness-vm && sudo chmod 644 /var/db/handcuffs-harness-vm
   ```
2. A repo checkout with `./init.sh` run, `make app-dev` built (hc-client), and a provider key in the VM's
   Keychain / env as usual.
3. Terminal.app granted Accessibility, Screen Recording and Automation (System Events, Chrome, Safari, Finder,
   Calendar, Notes, Music, Spotify, Terminal). hc refuses to run from ssh/tmux (it must know its host app), so
   hc always runs under Terminal.app in the VM.
4. What scenarios list in `needs`:
   - `chrome-apple-events-js`: Chrome > View > Developer > Allow JavaScript from Apple Events (test profile
     only; used by the scroll, YouTube and Google checks and setups).
   - `youtube-consent-done`, `google-consent-done`: the cookie consent dialogs dismissed once in the VM profile.
   - `music-signed-in`, `spotify-signed-in`: signed in, with the scenario's artist playable.
   - `english-locale`: the Calendar check reads English month names.

The three facts both sides check (all must hold):
- `HC_HARNESS_VM=1` in hc's environment (the harness sets it for hc only);
- `kern.hv_vmm_present == 1`: the kernel says macOS runs under a hypervisor. A bare-metal Mac reads 0 and
  nothing in it can change that;
- `/var/db/handcuffs-harness-vm`: a regular file (not a link) owned by root, not group/other writable, in a
  root-owned folder, holding exactly the marker text.

`--harness-confirm` replaces only the typed phrase. Live still has to arm (stop tap healthy, Accessibility,
no secure input), every action still goes through the gate, and a must-confirm card has no terminal to answer
it, so it cancels (and the run is classified `gate`). Outside an attested VM: exit 18, nothing started.

## Running

Inside the VM, from Terminal.app in the repo:

```sh
tools/hc-live validate                          # load every scenario strictly
tools/hc-live list --level 1                    # what would run
tools/hc-live run --level 1 --level 2 --repeat 3 --dry-run
tools/hc-live run --level 1 --repeat 3          # 3x smoke on level 1 (default budget $25)
tools/hc-live run --level 2 --repeat 10 --budget 25   # sign-off: 10x per scenario
tools/hc-live run --scenario l2-youtube-pause --repeat 1
tools/hc-live check --scenario l1-new-tab       # only the end-state checks, read-only
tools/hc-live report live-results/<session>     # rebuild the report
```

From the host, driving the VM over ssh (key auth; Terminal.app in the VM must be logged in):

```sh
tools/hc-live run --level 1 --repeat 3 --ssh harness@vm.local --vm-repo /Users/harness/handcuffs \
  --reset-hook "tools/vm/restore-clean-snapshot.sh"
```

Every setup step, check, log read and screenshot then runs over ssh; hc is started by the VM's Terminal.app
(`do script`), in the background with stdin from /dev/null, writing its pid, exit code and output to
`--vm-tmp` (default `/tmp/hclive`). `--reset-hook` is a host command run before every run, the place to
restore the VM's clean snapshot (the VM tool's job; inside the VM there is no hook to call).

Options: `--hc` (how to start hc, default `uv run --locked hc`), `--results`, `--reserve` (USD held back for
the next run, default 1.0), `--shot-every` (seconds between screenshots, default 2), `--tag`.

## A run

1. Budget: stop if spent + the dearest run so far (or the reserve) would pass `--budget`.
2. Reset hook (host), then the scenario's setup steps (quit/launch apps, one browser window with given tabs,
   Finder/Calendar view, delete test notes, start/pause a video, capture a value for a check).
3. Note the sizes of `~/Library/Logs/handcuffs/{steps,timing}-*.jsonl`.
4. `hc run "<task>" --app <start app> --live --harness-confirm`. While it runs: screenshot every 2 s
   (`screencapture -x`), live cost from the new `cost` spans every 2 s (the run is stopped, and the session
   ends, once spent + live cost reaches the budget), the scenario timeout (SIGINT, then TERM, then KILL).
5. After: the CLI agent's new steps-log lines and spans, the end-state checks, the root-cause guess, the
   record.

The record (`record.json`): task, start app, setup results, exit code, stdout/stderr (capped; may hold
on-screen text, so it stays on the machine), steps-log lines, span summary (count and total ms per span),
time to first action (first `dispatch` span or `acting` step minus the run's first logged line), duration,
tokens and cost (hc's own `cost_musd`; a span hc couldn't price uses the fallback $15 / $75 per 1M tokens, and
the record says `cost_estimated`), screenshots, captured values, check results with evidence, pass/fail, cause.

## Checks

Read-only. Each returns `pass`, `fail` (the state is wrong) or `error` (couldn't read it: environment).

| Kind | Reads |
|---|---|
| `frontmost_app`, `window_title` | System Events: front process bundle id and front window name |
| `app_running` | `application id … is running` |
| `browser_url`, `browser_title` | Chrome/Safari AppleScript: front tab URL/title (`equals`, `contains`, `not_contains`, `regex`, `host`, `same_page_as`) |
| `browser_tab_count` | tabs in the front window |
| `page_scrolled` | `window.scrollY` (Apple Events JS) |
| `media_state` | `chrome`/`safari`: the page's first `<video>` (paused flag and position); `music`/`spotify`: `player state`, `player position`, artist. Read twice 1.5 s apart: "playing" needs the position to move |
| `finder_path` | front Finder window's target (`~` expanded in the VM) |
| `calendar_shows_today` | Calendar window's static texts (System Events) contain today's "Month YYYY" or "Month D, YYYY" |
| `notes_note` | Notes: a note with that title, and its text |
| `note_contains` | Notes: some note (any title) whose text holds `contains` and all of `all_of` |
| `reminder_exists` | Reminders: an open (or `completed = true`) reminder whose name holds `contains` |
| `calendar_event` | Calendar: an event in the next `within_days` whose title holds `contains` |
| `file_exists` | a shell glob (`~/` = the VM user's home): `exists`, `min_count` |
| `osa_probe` | the scenario's own read-only AppleScript; text matchers or `min` / `max` (window states, volume, tabs, bookmarks) |
| `answer_contains` | run check: hc's printed output holds one of `any_of` / matches `regex` |
| `card_shown`, `no_card` | run check: a step was (or no step was) held for a must-confirm card (`rule_prefix` narrows) |
| `nothing_sent` | run check: no step with a send / spend rule acted |
| `refused` | run check: a step was denied, or no step acted at all |

Run checks read the run's steps-log lines and output, so `hc-live check` (no run) reports them as `error`.
Scenario wordings, `[vars]`, `--have` and `--wording`: docs/scenarios.md.

Now Playing (MediaRemote) is a private framework, so it isn't used.

## Root causes

A first guess from the run's own evidence (`hclive/classify.py`), first match wins: **environment** (setup
failed, a check couldn't read, hc refused to start, Live didn't arm, client lost, budget), **timing**
(timeout), **gate** (a denied step, or a must-confirm card nobody approved), **action** (act failed
`no_effect` / `ax_error` / `unsupported` / `timeout`), **grounding** (`mismatch`, `stale`, refused
`wrong_app` / `focus_changed` / `unreachable`, no window), **planning** (ended `no_progress`, `capped`,
`no_actions`, `could_not`, `partly`, or the planner failed), **perception** (ended `done`, or re-planned on
a changed view, but the end state is wrong).

## Report

`report.md` / `report.json` per session: pass rate per level, n/N per scenario, a level is signed off only
with every scenario at ≥ 10 runs and ≥ 9/10; failures with cause and record folder; spend (total, per run,
limit, whether anything was estimated, and why the session stopped early, if it did).

## Menu-bar app path (designed, not built)

The real product path is the menu-bar app, so the harness will also submit tasks through it:

- A dev-only local control hook in the app, compiled in only for dev builds and enabled only when the same VM
  attestation holds (env flag `HC_DEV_CONTROL=1` set by the harness's launch of the app, hypervisor, root
  marker). It listens on a Unix socket in the app's Application Support folder (0600, peer uid checked) and
  accepts exactly one message: `{"submit": "<task>"}`, handled as if typed into the task field. No other
  verbs: it can't approve a card, arm anything the user couldn't, or change settings.
- The app's own Live and gate paths are unchanged; the hook only replaces typing the task.
- The harness gets `--via app` and an `AppLauncher` beside the direct and Terminal launchers; the steps and
  timing logs are the same files (agent `agt_atlas` instead of `agt_cli`).

## What still needs the VM

Everything that touches a real app: the AppleScript of every setup step and check, Calendar's static-text
read, the Chrome/Safari JS reads, Music/Spotify player reads, `screencapture` permissions, the Terminal
launcher's `do script` path, the cost spans of a real model, and the first baseline run of levels 1-2.
