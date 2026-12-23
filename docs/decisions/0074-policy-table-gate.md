# 0074 — The safety gate from one policy table

**Status:** accepted (human plan 2026-12-23, docs/launch.md § V step 6; ADR 0073 item 7). Merged without deep
review (human 2026-12-23); one security-reviewer pass. Extends ADR 0067 (autonomy) and ADR 0072 (return-smart);
replaces the `[asks]` switches of `rules/confirm.toml`.

## Context

The gate grew stage by stage, and 22 live bugs on 2026-12-22/23 loosened it one case at a time (nine were the agent
blocking itself). Nobody could say from one place what the agent may do. The human decided the rows (docs/policy.md):
allow opening, searching, clicking, typing outside secure fields, scrolling, media, closing tabs and windows and
reading; ask for sending, spending and quitting with unsaved work; deny and hand back for secure fields, password
managers, System Settings / Passwords / Keychain, permission prompts, handcuffs itself, look-alike names, CAPTCHAs
and the payment step. Password managers and permission prompts asked before; they now deny.

## Decision

1. **One table, data.** `brain/hc/safety/rules/policy.toml` maps 21 situations x 17 action kinds to allow / ask /
   deny / n/a, each row with its rule id and the exact facts it reads. `hc.safety.policy` loads it once, refuses a
   file with a missing cell or an unknown kind, and pins floors in code (`DENY_FLOOR`, `ASK_FLOOR`): no edit can make
   a secure field, a password manager, a system-security app, handcuffs, a look-alike name, a permission prompt, a
   CAPTCHA or the payment step anything but deny, or a send, a spend or an unsaved-work quit anything but ask.
2. **Who decides.** A new `PolicyStage` (after fence text) decides the rows the table introduced straight from it:
   `deny.password_manager`, `deny.permission_prompt`, `deny.captcha`, `deny.payment_step`, and unsaved work
   (`always_confirm.quit`). The older detectors stay as fact providers and deciders for their rows (hard-deny,
   always-confirm, the name floor, ADR 0072's Return structure and model, ADR 0067's long-text and grant model).
   The send tap and the ADR 0067 switches are now the table's cells (`confirm_rules.from_policy`); `confirm.toml`
   may no longer hold `[asks]` or `tap`.
3. **Kinds for both paths.** `kind_of(action)` names a line action's kind; `CU_KINDS` maps the computer-use members
   and our extra tools. On the vision path the resolver's optional `policy_facts()` carries the member and the
   hit-test extras (`unsaved`, `captcha`, `payment`). A member's kind is added to the base kind and the strictest
   cell wins, so a member can only raise. No protocol change.
4. **Words only tighten.** CAPTCHA, card-field, wallet and discard words (English), and the existing send / pay
   word lists, can only add a stricter situation; every allow comes from structure.
5. **Matrix test and drift guards.** `tests/unit/safety/test_policy_matrix.py` runs every cell through the real
   default stages with native, web (Chrome) and Electron (Slack) facts. `test_policy_table.py` checks the floors,
   that docs/policy.md carries exactly the rendered table (`hc.safety.policy_doc`), and that every rule id the gate
   can report is named in the table and back.

## Cells that moved

Password managers (ask → deny); grant / consent words in a dialog, sheet, popover, consent page or system prompt, a
browser security override, and the grant model's "yes" (ask → deny); CAPTCHAs (allow → deny); a payment-card field
click, a wallet button, a card number typed anywhere (allow or spend → deny); Don't Save / Discard / Revert in a
sheet (allow → ask); quit or close with `unsaved` hit-test facts (allow → ask); a plain `keys return` in an editor's
document text area, the facts a typed line break already ran on (ask → allow).

## Security pass (one, 2026-12-23)

- HIGH, fixed: a press whose label also said close / quit / restart ("Close and Allow", "Install and Restart") was
  read as only a close or quit, whose permission-prompt cell is allow, and always-confirm returned that allow early,
  dropping its cards. A tap is now always a click plus any close / quit kind (strictest wins), and the
  permission branch returns early only on a deny. Regression tests in test_policy_matrix.py.
- MEDIUM (same cause, same fix): a wallet button with a close word dropped the payment-step deny to a spend ask.
- LOW, fixed: the editor Return reads only the editor apps, never a web text area with developer-tools pins.
- LOW, open: `confirm_rules.parse_rules` still accepts `[asks]` / `tap` (only `default_rules()` refuses them); no
  production caller loads another file.

## Consequences

- The gate's behaviour is one page; a change is a cell edit plus its matrix case, and the floors can't be edited away.
- Rows the human didn't decide keep today's behaviour and are listed as open in docs/policy.md: grant words in a
  normal window (ask), clicks with no AX element (deny, fail closed), a plain Return on an ordinary control (ask).
- A media key or Spotlight chord is still a key chord read against the focused element: on a CAPTCHA or payment field
  it denies. The vision path should gate them with the focus it really has.
