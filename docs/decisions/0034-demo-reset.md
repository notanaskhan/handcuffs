# 0034: `make demo` resets only throwaway targets it made

**Status:** accepted (F165, 2026-12-17). Contract: docs/sprints/F165.md, Rev 2 (evaluator items E1–E12;
the coordinator answered Q1–Q4 on 2026-12-17).

**Context.** The hero demo (F167, launch.md L9/L19) needs a known starting state. The L19 typed demo opens
Chrome and searches YouTube, types in Notes, opens Granola and quits Chrome after a confirm. Chrome, Notes
and Granola all hold the user's real data. F165's own test step 4 forbids AppleScript and settings writes.

**Decision.**

- **One folder, one fixed set of names.** Everything lives in
  `~/Library/Application Support/handcuffs/handcuffs-demo/`: `MANIFEST.json`, `handcuffs-demo-notes.txt`
  (the TextEdit target), `chrome-profile/` and `skills/`. Each folder holds a marker file with fixed bytes.
  The root must sit at its real path (`realpath(root) == root`), be named exactly `handcuffs-demo`, be ours and
  be private. At most one missing level above it is created, and that is recorded.
- **The manifest is untrusted.** It is checked against the fixed name set, and it can't name anything else.
  Removal never follows a symlink. A folder is removed only if it holds the exact marker, and only with
  `shutil.rmtree` while `avoids_symlink_attacks` is true. Unlisted entries are never removed.
- **Our listed doc is overwritten whatever its content**, because TextEdit edits it during a take. Its
  checksum is only reported.
- **Crash order.** The old manifest stays until the new one replaces it. A first run writes a pending
  manifest that lists every entry before making any of them. Any interrupted reset recovers to the same
  bytes.
- **Chrome runs as a separate instance** with a throwaway profile:
  `open -n -b com.google.Chrome --args --user-data-dir=<root>/chrome-profile
  --disk-cache-dir=<root>/chrome-profile/Cache --use-mock-keychain --no-first-run
  --no-default-browser-check about:blank`. A live reset refuses while any other Chrome main process runs
  (from any install location). That way the demo's "quit Chrome" can only reach the throwaway instance.
  make demo reads `ps` and never quits or signals anything.
- **TextEdit, the demo Chrome and FixtureApp running** are refusals too (exit 4), not things to quit.
- **No app scripting.** Notes and Granola are never touched. The take makes its own note with cmd+n.
- **Dry run by default.** The Makefile passes `--live` only when `LIVE` is exactly `1` on the command line
  and `DRY` is empty. A live run then needs a typed `y` at a tty, with no bypass.
- **Not an agent action path.** No input is posted, no `Action` is made, and nothing talks to the brain or
  the client. The safety gate does not apply. `apps.Runner` allows only `/usr/bin/open` and `/bin/ps`, as
  argv lists with no shell.

**Security review LOWs (folded in, 2026-12-17).**
- **Process check.** Any `ps` line that holds `Google Chrome.app/Contents/MacOS/Google Chrome` followed by a
  space or the end counts as a Chrome main process. That includes odd install paths such as `My -Apps`.
  Helpers end in another name, so they don't match. Anything else that matches errs toward refusing.
- **`created_parent`.** A recorded `created_parent` removes the parent only for the default root, the
  `handcuffs` folder. With `--root` it is never removed, because a manifest can be forged.
- **`--root`.** Control characters (0x00–0x1f, 0x7f) are refused.
- **Options.** Abbreviated options are refused, so `--l` is not `--live`.
- **`MAKEFLAGS`.** GNU make counts `LIVE=1` inside an inherited `MAKEFLAGS` as "command line". That covers
  the environment and a parent `make ... LIVE=1`. So any `LIVE` in the `MAKEFLAGS` that make started with
  forces a dry run. make 3.81 (macOS) passes the starting environment to `$(shell)`. A make that exports
  `MAKEFLAGS` to `$(shell)` (4.4+) therefore always stays dry, which is the safe side. The typed `y` blocks
  a live run in any case.
- **Unmarked tree after a crash.** A crash inside `make_tree`, between its `mkdir` and its marker, leaves
  an unmarked tree. Such a tree is ours only if it is empty, or holds only the marker's `..<hex>.tmp` temp
  files. Anything else in an unmarked tree is refused (evaluator LOW).
- **Piped input.** A piped `y` is never a confirmation, because `ask_tty` needs `isatty()` (evaluator
  MEDIUM, tested).
- **One descriptor.** The root is opened once by the survey, and every write goes through that
  descriptor. An ancestor swapped after the checks can't redirect the writes. Known limit: the final
  `rmdir` of an empty root still goes by path.

**Sources (checked 2026-12-17).**
- Chromium at main `56f7018e992fb7aab670b926531143a2b1c347ab`:
  `chrome/common/chrome_switches.h` has `kUserDataDir`, `kDiskCacheDir` ("Use a specific disk cache location,
  rather than one derived from the UserDatadir"), `kNoFirstRun` and `kNoDefaultBrowserCheck`.
  `components/os_crypt/common/os_crypt_switches.h` has `kUseMockKeychain` (Apple only).
- Chromium `docs/user_data_dir.md`
  (<https://chromium.googlesource.com/chromium/src/+/HEAD/docs/user_data_dir.md>): on Mac, a profile under
  `Library/Application Support` gets its cache under `Library/Caches/<same relative path>`. That is why
  `--disk-cache-dir` is set inside our tree.
- `man open` (`-n`, `-b`, `--args`).
- All five switch names were found in the installed Chrome 159.0.8154.59 framework binary.
- Versions on this Mac: macOS 27.2.1, TextEdit 1.21, Granola 7.934.4. Python is CPython 3.14.3, where
  `shutil.rmtree.avoids_symlink_attacks` is true.

**Known side effects outside the folder** (disclosed, not cleaned):
- **Chrome.** The throwaway instance shares the app-wide prefs `~/Library/Preferences/com.google.Chrome.plist`,
  `~/Library/Saved Application State/com.google.Chrome.savedState` and Launch Services state.
- **TextEdit.** It adds the doc to Recent Documents, keeps window state in its container, and stores
  **Versions** of the doc in the volume's document-revisions store. `make demo-clean` can't remove those
  versions; macOS purges them.
- **Notes.** The cmd+n note from the take lands in the user's **real** Notes account, which may be
  iCloud-synced. `make demo-clean` can't remove it. F167's doc must tell the human to delete it.

**F167 risks recorded here.**
- cmd+n goes to whatever app is frontmost, so the take must check that Notes is frontmost before pressing it.
- F140 has no skills-dir override yet. Proposal: `HC_SKILLS_DIR`, which F167 points at `<root>/skills`. Until
  then, demo skills would land in the real skills folder.

**Alternatives rejected.**
- **A Notes folder made by JXA.** It conflicts with F165 step 4, and it scripts the user's real Notes
  database.
- **Quitting the user's Chrome for them.** It touches the user's session, so it was rejected.
- **A non-tty `--yes`.** It would be a confirm bypass, so it was rejected.
