# 0039: Held-ledger process identity and reserved shortcuts

**Status:** accepted for the build (F064, 2026-12-18). Contract: docs/sprints/F064.md, Rev 2, approved by the
evaluator. The security review is still pending.

## Context

F049 built the keys executor on top of F032's held ledger. Three gaps were left open:
- **Key-ups to a reused pid.** The ledger releases keys by pid alone. If the app quits and its pid is reused, a
  stuck entry's up (kept until the stop release) or a journal entry (kept until the next start) can land in
  another process.
- **The task-bar hot key.** F180 registers it system-wide with Carbon `RegisterEventHotKey`. An agent `keys` act
  for that combination could open handcuffs' own task bar.
- **Focus checks.** Focus was re-checked only before the first down and the key down.

## Decisions

### Process identity per ledger entry

**The read.**
- `ProcessFacts.processStart(pid:)` reads `sysctl` `KERN_PROC_PID` `p_starttime` and returns a three-way
  `ProcessStart`:
  - `.started(ms)`;
  - `.noProcess`: an empty answer, another pid's record, or `ESRCH`;
  - `.unknown`: any other failure.
- `HeldLedger` takes this read as a **required** closure. There is no default, because a default would be a
  silent bypass. Guardrail G-K1 allows only the real read, or plain forwarding where the parameter is declared.

**The ledger.**
- **Down.** A down is recorded only on `.started`, with that start stored in `HeldEntry.startMs`. Otherwise it is
  `.gone`: nothing is recorded or posted.
- **Purge.** Every down, up and release reads each pid once. Before anything else, entries for that pid with
  another start (or with no process now) are dropped without an up. Their stuck mark is cleared and the journal is
  rewritten. So a dead process's modifiers never flag or block keys for the new one.
- **Ups.**
  - An up is posted while the start matches, **or when it can't be read**. A read error is not proof of reuse, and
    a missing up can leave a key stuck.
  - An entry without a start is never posted.
  - A dropped up returns `.gone` and is listed in `ReleaseReport.skipped`. It is not a failure, so it never ends
    Live and never logs the failure line.

**One combo, one process.** The executor pins the first down's start. Every later down and every up of that combo
passes `expecting:`, so a pid reused mid-combo gets nothing more. That includes an up for an input that was
already dropped as stale.

**Crash replay.**
- For each pid, the start is read **before** the identity (bundle + launch) is matched. That start stamps the
  sealed `restoring` ledger, and the release compares it with a fresh read.
- A writer whose start can't be read is treated as still running: its file is left alone.
- A record whose app start can't be read stays in the file for the next start, counted as failed.

**Journal.** `HeldInputJournal` caches identities by (pid, start), so a reused pid is journaled with its new app's
identity. The held-input file format is unchanged: `startMs` lives only in memory.

**Scope.** An up for an input that isn't held, without `expecting`, keeps F032's behaviour (posted before the
seal).

### Reserved shortcuts (the task-bar hot key)

- **Where the check runs.** `HCInput.ReservedShortcuts` lists every F180 preset as (virtual keycode, modifiers):
  ⌃⌥Space (49), ⌃⌥⌘Space (49) and ⌃⌥⌘T (17). Ladder row 17 refuses a combo with `wrong_app` when the keycode it
  would post equals an entry's keycode and its modifiers contain the entry's (superset).
- **Why the keycode.** Carbon matches the virtual key code, whatever the layout. The SDK header says
  `inHotKeyCode: The virtual key code of the key to watch` (`CarbonEvents.h`, MacOSX27.3.sdk, line 15447,
  checked 2026-12-18). So the check runs on the client, after `KeyLayout`: the brain only sees characters.
- **Why no cross-process read.** F180 stores presets only, so every preset is refused, whichever is active. No
  cross-process read, no message, nothing to tamper with.
- **Drift.** A test compares the table with `HCAppCore.Hotkey.presets` on (keycode, exact modifier set).
- **Hand-offs.**
  - F102 adds the push-to-talk key here if it is a global hot key.
  - A future shortcut recorder must deliver the active spec to the client before it ships.

### Focus before every down

`ActExecutor.keys` checks the latch, Live, Secure Event Input and the judged focus before **every** down. Ups are
never gated: once a down is posted, its up is always attempted.

### Reporting order for `keys` (first match wins)

1. An up failed twice → `failed/ax_error`, and Live ends.
2. Latch or Live set → `refused/stopped` or `not_armed`.
3. A down was refused (the ledger sealed) → `refused/stopped`.
4. A down was `.gone` → `refused/unreachable`.
5. The key down was posted and an up was `.gone` → `unverifiable`.
6. Focus, secure or layout → as before.
7. A down post failed → `failed/ax_error`.
8. Otherwise → `verified`.

**A stop after the key down answers `refused/stopped`**, not `unverifiable`:
- Stop precedence is the same everywhere in the act path.
- Keys have no read-back on the client (F061), so `unverifiable` would add nothing.
- The brain never retries after a stop.

## Consequences

- One extra `sysctl` per pid per ledger call (microseconds; under the lock, never calling back into the ledger).
- A failed process-start read costs a refused down (safe side), never a dropped up.
- The brain still asks for confirmation of combos the client will refuse. Proposal P1: a brain hard-deny of system
  and reserved combos.
