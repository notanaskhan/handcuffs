# 0048 — Undo journal: brain-side, recorded before the write, settled from F061's effect, memory only

**Status:** accepted for the build (F062, 2026-12-18). Contract: docs/sprints/F062.md with Rev 2, Rev 3 and
Rev 3.1 (evaluator approved). Evaluator verdict on the build and the security review are still pending.
Supersedes in part ADR 0041's "What F062 must do" (journal at `onPlan`).

## Context

Spec B-12 and US-10: the agent records every text change it makes, so that it can undo it without telling
the user to press ⌘Z. ADR 0041 left an undo gap: Live inserts had no journal, so they ran only in batch B
against FixtureApp. The F058 security review asked for three things: (a) a code-level guard on Live typing
until undo exists; (b) the range journaled must be the one read back after the write; (c) the journal is
never logged, spanned or crash-reported, honours Private mode and keeps only what undo needs.

## Decisions

### 1. The journal lives in the brain (`hc/act/journal.py`), recorded in `ActSender.deliver`

- The brain already holds what undo needs except the range: agent, action id, app (bundle id, pid),
  fingerprint and the text it is about to send. Every act on every path leaves through `ActSender.deliver`
  (single act producer), so one hook covers planner, confirm "Now", and future instant, replay and MCP paths.
- The entry is recorded **before** the stop and expiry checks and the write, with no `await` between it and
  the write (guardrail). Any exception from `record` means the act is not sent (`act.journal_refused`).
- The client keeps no journal and no copy of the text. `ActExecutor.onPlan` stays a test seam (production
  passes none); `InsertPlan`'s description, debug description and mirror omit the text.
- `journal` is a required `ActSender` argument; `cli/run_cmd.py` is the only production construction site
  and gets the type re-exported through `hc.session.act_send` (cli may not import `hc.act`).

### 2. Settled once, from F061's effect (ADR 0047)

`hc.session.act_journal` maps `classify(Verb.PUT, status, reason, act_us, bound=True).effect`:

| Effect / local outcome | Journal status |
|---|---|
| `none` | `not_applied` |
| `maybe` | `uncertain` |
| `changed` | `applied`, only for an insert whose range passes the brain's own checks; else `uncertain` |
| never written (stop, expiry, no bound send, record refused) | `not_applied` |
| a raising send, a cancel or an error once the write had started | `uncertain` |

- Settle happens once, only from `pending`; later settles are ignored (a count only).
- `act_us` rule (a wire rule F184 must keep): on a failed insert the client sets `act_us` iff the
  `kAXSelectedText` write was attempted. That is what makes F061's effect right for inserts.
- A cross-test (T47) asserts `not_applied` iff effect is none and `applied` iff effect is changed, over F061's
  whole `put` matrix, so the two mappings can't drift.

### 3. The range is proven by the client right after the write (protocol v1.8)

- After a byte-exact read-back, `TextInsert` reads the caret once. It reports `act_result.range =
  (location, UTF-16 count)` only when the caret sits exactly after the insert with nothing selected, and the
  span fits Int32. Otherwise `range` is null and the status stays `verified` (the brain then settles it
  `uncertain`). A user selection replaced in the re-read → write window reads back as `failed/mismatch`
  with no range, so the journal never claims `old_text ""` for it.
- The brain re-checks: insert only, `0 ≤ location ≤ 20,000` (the client's read bound, pinned equal by a
  test), length equal to the journaled text's UTF-16 length, end ≤ 20,000 + 4,000.
- **The range is a write-time proof only.** The user or the app may edit the field afterwards. F063 must
  re-observe, re-verify the fingerprint and pid/bundle, and re-read the text at the range before restoring,
  and refuse unless it is byte-exact `new_text`. The journal never tracks later edits.

### 4. Storage and privacy

- **Memory only** (plan Q21): no file, so there are no permissions to set and nothing to encrypt. At most 32
  entries per agent (oldest settled first; a journal full of pending entries refuses); text ≤ 2,000 chars
  (the wire cap). No time-based expiry: entries live until `Session.aclose()` clears them. A stop keeps them
  ("undo that" after a stop is a use case).
- Only what undo needs: `action_id, agent, bundle_id, pid, fingerprint, op, new_text, old_text, location,
  length, status, ts_ns` (pinned by a test). Never the field value, read-back, label, window title, prompt,
  ticket or rule ids.
- Never on disk, in a log, in a span or in crash output: the module imports no I/O, serialisation or logging
  module (guardrail), its text fields are left out of every repr, refusals carry a fixed cause only. The
  `result` JSON record gains only `"journal": "<status>"` for text acts (never the range or text).
- Never read for a model: only `act_send`, `act_journal`, `run_cmd` (and F063's `act/undo.py`) may import it.
- Private mode: the journal is latched to the one app and refuses any other app's act (defence in depth after
  the gate and `Session.submit`); the one app keeps its undo.
- Residual: Python `str` can't be zeroed; the text stays in the brain's heap until collected. It is the same
  text the dispatcher already prints on its `acting:` line.

### 5. Live typing guard until F063 (`hc/safety/pre_undo.py`)

**Removed by F063 (ADR 0059), 2026-12-21.** P1 is carried there (a keys act blocks undo of earlier typing).

- `PreUndoTypingStage`, in `default_stages()` right after scope, denies in Live a `put` and a `keys` whose
  gate reasons carry `keys:type:` or `keys:delete:` when the app is not exactly in
  `PRE_UNDO_LIVE_APPS = {dev.hcfixture.FixtureApp}` (rule `deny.live_typing_no_undo`). Rehearsal is unchanged
  but its `planned:` line says `(Live: blocked until undo is ready)`; the Live deny line ends with
  `(Live typing only works in the practice app until undo is ready)`. Both strings are fixed and persona-free.
- This is a deliberate, temporary Rehearsal ≠ Live difference. **F063 deletes the stage** (and its tests).
  Text-editing keys bypass the journal (proposal P1); that only matters once F063 removes the stage, so
  F063's contract must carry P1.
- Decision 1 for the human: the demo types into TextEdit, which this guard blocks. Options: merge F063 first;
  add `com.apple.TextEdit` here by explicit decision; or drop the guard. The default built is the strict one.
- Tests whose subject is another stage drop this stage (`tests/unit/safety/stage_support.py`) or widen its
  allow-list as the human could (`lift_pre_undo_guard`). Its own tests, the stage-order tests and the
  action-path guardrails use the real gate.

### 6. Deviations from the contract (none weaken a check)

- The "range only with verified" rule is expressed in the JSON Schema too (`if/then`), so no differential
  allow-list entry was needed; the model-level `location + length ≤ Int32` sum check was dropped from the
  wire (both fields are bounded; the brain backstop and the Swift Int32 check cover the sum).
- The I12 import rule is a module-level allow-list test (`tests/guardrails/test_journal_static.py`) rather
  than package-level HARD edges, which would be coarser.
- The F048 action-path guardrail reserved `act/journal.py` for the undo path; the journal produces no act, so
  only `act/undo.py` stays reserved for F063.
- The Swift wire type is `InsertedRange` (`TextRange` collides with a system type).
- The backstop's end bound is `20,000 + 4,000` (the 2,000-character cap is up to 4,000 UTF-16 units), not
  `+ 2,000` as Rev 2 R11 wrote.

## Sources

No new dependency and no new Apple API: the caret read is the existing `kAXSelectedTextRangeAttribute` read
(ADR 0041 sources, checked 2026-12-18).
