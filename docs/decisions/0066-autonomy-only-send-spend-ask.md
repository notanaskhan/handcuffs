# 0066 — Extreme autonomy: only sending and spending ask, plus the security floor

**Status:** accepted (human decision 2026-12-22, docs/progress.md "Human decisions (product mode)", docs/launch.md
§ P). Merged without deep review (human 2026-12-22); one security-reviewer pass. Narrows ADR 0055's one-tap set.

## Context

ADR 0055 (smooth by default) left these as one tap: spend, delete (incl. unplaced key combos and select-all-erase),
send, quit, grant, any action in a high-risk app, and facts the gate couldn't read. The human wants "extreme
autonomy" by voice: multi-step, multi-app tasks that finish on their own. Their words: only sending and spending
ask (once); everything else that asked before just runs; macOS permission grants and password managers stay as a
security floor; double-Esc/Stop and never typing into secure fields stay.

## Decision

- **Still one tap.** Send (`always_confirm.send`, name floor Send/Submit, Return outside a search field, a line
  break where it isn't allowed to just run; so Return in a terminal still asks). Since the security pass the
  Return-equivalents ctrl+m, ctrl+j and ctrl+o (any modifiers but cmd; `keys:send:control`) and typed text
  holding a control character other than tab and the line breaks (`put:control`) are sends too, in every app:
  they used to be caught as unplaced deletes or by the high-risk card, and would otherwise run a typed terminal
  command with no ask. (The planner language already refuses control characters in strings.) Spend (`always_confirm.spend`,
  name floor Pay). Grant (`always_confirm.grant`, unchanged; hc.safety.grant is untouched here). Password
  managers: a new rule `risk.password_manager` with its own list in `rules/risk.toml` (1Password incl. the
  `com.agilebits` family, Bitwarden, Dashlane, KeePassXC, LastPass, Proton Pass, Enpass), asking on launch and for
  every app-touching verb inside, with a code-side floor (`MIN_PASSWORD_MANAGERS`) and no switch. `risk.error`.
  The reading floors that guard send and spend: a failed read, bidi controls, a name over FIELD_CAP, mixed-script
  look-alikes, anything unreadable while a dialog, sheet, popover or consent row is shown.
- **Now just run, with `note:<rule id>`.** `always_confirm.delete` (incl. `keys:unplaced`), `name_floor.delete`,
  `always_confirm.quit`, `risk.high_risk_app` (terminals, IDEs, editors, Installer, Script Editor, Automator,
  Shortcuts; the list and its loader floor stay), `risk.select_all_erase`, and `name_floor.oversized` for a tap
  into a native text field or area (AXTextField/AXTextArea, `in_web` exactly False, not a combo box) in a
  normal window whose only unreadable fact is a long value (a long note: `name_floor.long_text_tap`; its name
  is still read for send/pay/delete words). Web text boxes keep asking: a page could hide a price past the cap. The note is kept in the
  decision's reasons, so the outcome/timing logs and the "did X" line still show the class.
- **One switch back.** `rules/confirm.toml` gets `[asks]` with exactly five bools (`delete`, `quit`,
  `high_risk_app`, `select_all_erase`, `unreadable`), all false as shipped. `true` restores the old one tap for
  that class. The loader refuses any other key (so send, spend, grant, password managers, credentials or secure
  fields can't be switched there) and non-bools; a file without `[asks]` asks for all five (fail closed). The
  switches reach `AlwaysConfirmStage`, `RiskStage` and `NameFloorStage` through `default_stages`. Tests of the
  relaxed classes' own mechanics run with the switches on (`pytest.mark.asks_on`); the shipped policy is pinned
  in `tests/unit/safety/test_autonomy_policy.py` and the updated red-team rows.
- **Unchanged.** Hard denies (secure fields and credentials, never-allowed apps incl. System Settings, Passwords,
  Keychain Access and handcuffs itself, look-alike names, claims, scope, Private mode, unparseable keys), the
  focus/stale checks, Rehearsal by default, double-Esc/Stop, Sends and Spends on behind one tap (F188).

## Not done here (and why)

- **"Unreadable or unnamed controls in normal windows."** In the current gate an unresolved target or focus is
  denied by hard-deny first (`deny.secure_field`, `secure-unknown`), so relaxing `name_floor.unknown` for it would
  change nothing; that rule belongs to the chrome-focus work. Unnamed controls only ask inside dialogs, through
  `grant:unnamed`, which the music-fixes work (model check for unreadable dialog labels) owns. Bidi, oversized
  names and mixed-script look-alikes keep asking because they can hide a Send or Pay word from the readers.
- **Close** already just ran (F195, `note:always_confirm.close`).

## Security pass (2026-12-22)

One security-reviewer pass: 1 HIGH (ctrl+m/ctrl+j/ctrl+o ran a typed terminal command with no ask once
unplaced keys and high-risk apps became notes), 1 MEDIUM (typed control characters into a terminal), 2 LOW
(`long_text_tap` in web content and combo boxes; the hostile suites run only with every switch on). Fixed: the
HIGH, the MEDIUM and the first LOW as above, plus a shipped-policy red-team file (`test_rt_autonomy.py`). Open
(LOW, backlog): run the hostile and red-team modules under both switch settings.

## Consequences

- The agent can delete files and data, quit apps, discard unsaved work and act in terminals and IDEs without a
  card. Typing a command into a terminal and pressing Return is still a send (one tap); typing without Return is
  not. Undo covers text only (L29); a deleted file is in the Trash only if the app put it there.
- A prompt-injected page can now steer the agent to these actions without a card (it already could for
  just-runs actions since ADR 0055). Stop, the visible cursor and the "did X" line are the stand-ins.
- The decision model (F092) runs only after a card, so it is no longer consulted for these classes.
