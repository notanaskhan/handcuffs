# 0059 — Undo command: journal pick, re-verify, an expect-checked `replace_range` through the gate

**Status:** accepted for the build (F063, 2026-12-21; numbered 0059 at merge: F106 holds 0057, F120 0058). Contract: docs/sprints/F063.md with Rev 2 (evaluator
approved). Evaluation and security review pending (run by the coordinator). Builds on ADR 0048 (undo journal).

## Decisions

1. **One action shape, no new verb.** Undo is `put <ref> at range` with args `{text, at: "range", location,
   length, expect}`, built only in `hc/act/undo.py` (the parser can't produce it; `ticket_body` maps it to the
   wire `replace_range` only in that exact shape, with `length >= 1` and `expect`'s UTF-16 length equal to
   `length`). It goes `Session.submit → Gate → Dispatcher → ActSender` like every other action (path `undo` in
   the F048 registry). `expect` is always redacted by the dispatcher.
2. **Pick, re-verify, re-read, re-check.** The agent's newest insert/set entry; only `applied` is undone
   (LIFO). A fresh observation must show the same bundle id and pid and the journaled fingerprint exactly once,
   on a text role that isn't secure. A complete value (< 2,000 scalars) must hold the typed text at the range,
   byte-exact in UTF-16 units, or no act is built (`changed`). Right before the submit, the entry must still be
   applied and still the newest.
3. **The client checks again** (protocol v1.11, renumbered from v1.10 after F186 merged: `replace_range.expect`). `TextRestore` writes only if the
   field's units at the range equal `expect`'s; otherwise `refused/stale`, nothing written. Then a range write,
   a re-read, one `kAXSelectedText` write and a byte-exact read-back; the user's selection is put back (shifted
   on success) behind the effect gate. `act_us` is set iff the text write was attempted, so F061's effect is
   right for every outcome.
4. **Settling.** The target entry follows the undo act's own journal entry (which `ActSender.deliver` settles
   on every path, including a cancel): applied → `undone`; uncertain/pending → `uncertain` (never retried);
   otherwise unchanged. A `replace_range` entry settles `applied` without a range and is never picked (no redo).
5. **P1** (F062 § 11). A `keys` act blocks undo of every applied (and pending, once it applies) entry of its
   app instance. All combos count.
6. **Trigger in v1.0.** `undo_last(session, io)` is the API (for F190's button). `hc run --live` offers it on
   the run's terminal prompter after the task, while armed: only exactly `undo` + Return undoes; LIFO; 30 s
   timeout; tracked by the stop switch. Undo never shows a card: a confirm decision ends it with a fixed line.
7. **The pre-undo guard is gone** (`PreUndoTypingStage`, `deny.live_typing_no_undo`, ADR 0048 § 5).

## Residuals
- The `expect` check can't tell the agent's text from identical text the user moved into the range.
- Live `keys` edits (cmd+v/x/z, delete, Return) now run outside FixtureApp without undo; P1 only blocks undo
  of earlier typing. Taps and picks that edit text (a Clear button, Edit ▸ Paste) aren't journaled; only the
  `expect` check protects undo from them.
- Undo of `set` / replaced text is deferred with F059 (ADR 0055 says "typed or replaced"); inserts only.
- An app brought forward for the task and sent home at its end is off stage: undo says `unreachable`.
- Fingerprints include the window title and the frame bucket; an app that retitles its window or grows its text
  view on edit makes the field unfindable (`field_gone`, safe). Batch B UB3 measures TextEdit.
- A skipped selection restore (logged with a cause code) leaves the caret where the restore left it.

## Hand-offs
- F190/F120: the journal must live per app tree, not per task `Session` (`Session.aclose` clears it); the undo
  act carries the session's `task_seq`; an undo-only fingerprint tolerance may be needed (UB3).

## Sources
No new dependency or Apple API: the same `kAXSelectedTextRange` / `kAXSelectedText` / `kAXValue` calls as
ADR 0041 (checked 2026-12-18).
