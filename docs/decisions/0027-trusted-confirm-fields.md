# 0027 — Trusted confirm-card fields: the action line, why, and binding to the decided action

**Status:** accepted (F138, 2026-12-17; contract docs/sprints/F138.md Rev 2)

**Context.**
- The F047 security review raised a MEDIUM, which F036 lists as Live prerequisite (1). A confirm card
  showed the target label (screen text) and the typed text, but nothing trusted saying *what* would happen.
  So a hostile label such as `action: tap Cancel` could pass for the action.
- F044 had already added trusted `why:` lines (rule ids through a fixed table). They came after the agent
  and app names, which are untrusted.
- F153 (the app pop-up) has to show the same thing, so the values need to be typed fields, not a formatted
  string.

**Decision.**
- **`hc.session.confirm_fields`** builds an `ActionLine` (verb, ref, closed-vocabulary args, name of the
  free-text arg) and a `Why` (rule id, table text).
  - The `ActionLine` is built from the `Action` only. It never reads the resolver, screen text or prose.
  - Each verb has a fixed target rule and a fixed key set. Anything else raises, so no card and no Yes.
  - `render()` re-checks its output against a strict one-line ASCII pattern.
  - Every leaf is a str, int, None or Verb, so F153 maps it 1:1 to JSON.
- **The keys combo is shown exactly as posted.** The wire sends `args.combo` byte for byte
  (`ticket_body._wire_args`). The gate's alias folding (`backspace` → `delete`) is only for
  classification. If the card showed the folded form, the card and the posted bytes could disagree.
- **Free text is never on a trusted line.** Put text, pick item, launch app name and the say/ask/find/
  done/fail text are named on the action line (`(typed text below)`), and shown only in the escaped
  untrusted block.
- **`ConfirmRequest.action` is required.** `text`, `action_line` and `why` are derived (`init=False`), so a
  caller can't supply them. The card's text is always what would be typed.
- **Card order:** header, `action:`, `why:` lines, then agent, app, target, text, footer, prompt. This
  applies to must-approve and heads-up cards alike.
- **Binding lives in safety.** `hc.safety.tickets.shows_decided_action` compares `action_digest(action)`
  with the gate's ledger record. Only safety may read the ledger. It uses the same `_matches` and
  key-epoch checks as ticket minting. `ConfirmQueue.confirm()` acts on the result:
  - a different action raises `ValueError`;
  - no current record, or a digest that can't be computed, cancels with no prompt. A Yes there could never
    be ticketed anyway.

**Consequences.**
- Rehearsal or evicted decisions passed to `confirm()` no longer show a card that was bound to fail. They
  are cancelled before the prompt.
- F068/F036 must build requests with the decided Action itself. The binding enforces that at runtime.
- The `confirm_show` wire fields are F153's. It maps `ActionLine`/`Why` directly; there is no protocol
  change here.
- Backlog (coordinator): a pty golden of the terminal card, and showing the resolved bundle id on
  `launch` lines.
