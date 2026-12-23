## 2026-12-23 — policy-gate: the safety gate from one policy table (branch policy-gate; not merged)

- **Why:** docs/launch.md § V step 6, ADR 0073 item 7: one allow / ask / deny table instead of one-off loosening.
  ADR 0074. Merged without deep review (human 2026-12-23); one security-reviewer pass.
- **Table:** `brain/hc/safety/rules/policy.toml` (21 situations x 17 kinds, rule id + facts per row, code-pinned
  deny/ask floors), loaded by `hc.safety.policy`; docs/policy.md carries the rendered matrix
  (`uv run python -m hc.safety.policy_doc`), what moved, and open questions for the human.
- **Gate:** new `PolicyStage` (after fence text) decides password managers, permission prompts, CAPTCHAs, the payment
  step and unsaved work from the table (`hc.safety.policy_facts` reads the facts; the resolver's optional
  `policy_facts()` carries vision hit-test extras and the computer-use member, which can only raise). The `[asks]`
  switches and the send tap are table cells now (`confirm_rules.from_policy`; confirm.toml may not hold them).
- **Moved:** password managers ask → deny; permission prompts (grant words in dialogs / consent / system prompts,
  browser overrides, grant model "yes") ask → deny; CAPTCHAs, card fields, wallet buttons, typed card numbers →
  deny; Don't Save / Discard / Revert in a sheet → ask; quit/close with `unsaved` extras → ask; `keys return` in an
  editor document (TextEdit, Notes, Pages, Mail) → just runs like a typed line break.
- **Tests:** `test_policy_matrix.py` runs every cell through the real stages (native, Chrome, Slack facts);
  `test_policy_table.py` (floors, doc drift, rule ids both ways, key kinds, raise-only members). Existing grant,
  autonomy, risk, launch and red-team suites updated to the table's decisions (each edit notes "policy 2026-12-23").
- **Security pass (one):** BLOCKED on one HIGH, fixed: a "Close and Allow" / "Install and Restart" press read
  as only close/quit dropped the permission deny and the grant/spend cards; a tap is now always a click too, and
  only a deny returns early. MEDIUM (wallet button + close word) fixed by the same change; LOW editor Return
  narrowed to the editor apps; LOW open: parse_rules still accepts `[asks]`/`tap` (no production caller).
- **Needs the human:** the open rows in docs/policy.md (grant words in a normal window, clicks with no AX element,
  a plain Return on an ordinary control, unsaved-work detection, English-only CAPTCHA/card words).
- **Note:** docs/progress.md was empty on main at 808bb833 (that commit deleted 2,944 lines); this entry is appended
  to the empty file. Restore the log from 808bb833~1 if the deletion was an accident.
