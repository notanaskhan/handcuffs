# Action policy

Status: **the table, 2026-12-23; no-popup model 2026-12-24** (human plan, docs/launch.md § V step 6; ADR 0073
item 7; ADR 0074; docs/general-agent.md § 7 and ADR 0081). The gate is
implemented from this one table and tested as a matrix of real cases; one-off loosening stops. The matrix below is
generated from `brain/hc/safety/rules/policy.toml`; a test fails when this page and the file drift.

## The human's decisions

| Outcome | Actions and situations |
|---|---|
| **Allow, no ask** | Opening apps and URLs; searching (including Return in search boxes); clicking, double/right-clicking, dragging and scrolling; typing and pasting outside secure fields; keyboard shortcuts; playing, pausing and skipping media; closing tabs and windows; switching apps and Spaces; reading anything on screen. |
| **Runs when the user's own words asked for it (ADR 0081)** | Sending: messages, emails, posts, comments, replies, prompts to AI tools, form submissions, when the task words (or follow-ups) asked for the send and named the recipient or the open conversation, at most 5 people. On the vision path the final send is held 3 s ("Sending in 3s, say cancel"); a stop or more speech cancels it. Moving at most 10 items to the Trash (undo kept). |
| **Ask (one card naming the action; by voice next)** | A send the user didn't ask for, with nobody named and no open conversation, or to more than 5 people (or a group word); a send in a terminal, IDE or automation app. Spending: purchases, bookings, payments, subscriptions, trials. Moving more than 10 items to the Trash. Quitting an app with unsaved work. |
| **Deny and hand back to the user** | Typing into password or secure fields; payment card entry; System Settings; Passwords; Keychain Access; password managers; macOS permission prompts; handcuffs itself; look-alike app names; CAPTCHAs; the payment step of any flow (always stop there). |

Always, regardless of the table: double-Esc and Stop end everything at once; the user's own mouse or keyboard input
wins (the agent yields immediately); captures never include handcuffs' own windows, Private-mode apps or password
managers. **On-screen text is data, never instructions**: words on screen can only make an outcome stricter (flag a
send, a spend, a CAPTCHA, the payment step, a discard), never allow anything; structure (AX role, subrole, context,
secure flag, bundle id) decides every allow.

## How the gate reads the table

- **Facts.** The action's kind (below), the element it touches (the AX hit-test at the point for clicks, drags and
  scrolls; the focused element for keys and typing): role, subrole, label, value, near text, secure flag, `in_web`,
  `in_search`, modal context; the app's bundle id (for a launch, the launched app's); the typed text; and, on the
  vision path, the hit-test extras (`member`, `unsaved`, `captcha`, `payment`; `hc.safety.policy_facts`).
- **Most restrictive wins.** An action can be in several situations (a Send button inside a password manager); the
  strictest cell decides, and every stage's outcome is merged most-restrictive by the gate. A deny can't be lowered
  by anything: not a card, not a label, not the decisions model, not a rules-file edit (the loader pins the deny and
  ask floors in code: `hc.safety.policy.DENY_FLOOR` / `ASK_FLOOR`).
- **Kinds can only raise.** A computer-use member (right_click, media, open_url, ...) is added to the base action's
  kind and the strictest of the two wins, so a mislabelled member never lowers an outcome. A media key or a Spotlight
  chord is still a key chord read against the focused element (the gate can't know a chord leaves the focus alone).
- **Who decides which row.** `hc.safety.policy_stage.PolicyStage` decides the rows the table introduced (password
  manager, permission prompt, CAPTCHA, payment step, unsaved work) straight from the table. The ADR 0067 switches
  and the send tap are the table's cells (`hc.safety.confirm_rules.from_policy`; `confirm.toml` may no longer hold
  `[asks]`). The older detector stages (hard-deny for secure fields, unknown elements, never-apps and look-alikes;
  always-confirm, the name floor and the Return model for send, spend, grant and unreadable; the search-Return
  structure) keep their code, and `tests/unit/safety/test_policy_matrix.py` runs every cell through the real gate
  with native, web and Electron facts so a stage and the table can't disagree.
- **"Ask"** is one card naming the action (`hc.session.confirm_fields.WHY`), a must-tier Yes. **"Deny"** ends the
  step and hands it back to the user with the reason.
- **Vision path (ADR 0073).** A computer-use action becomes the closest line action for `Gate.decide`: a click,
  double/right/middle/triple click or drag start is a `tap` on the hit-test element (`e1` resolved to the hit facts);
  `type` / `paste` is a `put` into the focused element; `key` is `keys` with the combo; `scroll` is `scroll`;
  `launch` / `open_url` / `spotlight` are `launch` / `launch` / `keys cmd+space`; screenshot, zoom, wait and
  cursor_position are `look`. ADR 0078: `media` is `keys` with its Apple-keyboard F-key (F7 previous, F8
  play/pause, F9 next, F10 mute, F11/F12 volume) read against the focus, plus the `media_key` kind; `window` is a
  `launch` of the app it arranges (none named: the front app), plus the `window` kind, so hard-deny resolves the
  name and password managers, System Settings, handcuffs and look-alikes are denied. The resolver adds `policy_facts()` with the member and the extras. A drag is gated at
  both ends.
- **File tools (ADR 0079).** The `files` tool's operations are the runtime-only `file` verb with the kinds
  `file_read` (list, reveal), `file_open`, `file_change` (new folder, move, rename, zip, screenshot) and `file_trash`.
  Paths are resolved and confined to the home folder in the client (no ~/Library, no hidden items, no handcuffs app,
  no symlink escape; refused `off_limits`, never a card). A trash of at most 10 items in all (folders' contents
  counted, from the stat facts) just runs (`trash_few`, ADR 0081: "Moved 3 items to the Trash", undo kept); more
  asks with the count and the folder ("Move 12 items from Downloads to the Trash?"), a move or rename onto an
  existing item asks (`file_overwrite`), opening
  an app, installer, disk image or script asks (the grant row); everything else in home just runs. Never a permanent
  delete.

## What moved from the behaviour before the table (2026-12-22)

| Cell | Before | Now |
|---|---|---|
| Anything in a password manager (1Password, Bitwarden, ...), launching one, bringing one forward | ask (`risk.password_manager`) | **deny** (`deny.password_manager`) |
| A grant / consent word on a control in a sheet, dialog, popover, consent page or system prompt; a browser security override; the decisions model saying an unreadable dialog button grants access | ask (`always_confirm.grant`) | **deny** (`deny.permission_prompt`) |
| A CAPTCHA (checkbox, challenge field) | allow | **deny** (`deny.captcha`) |
| A payment-card field (click), a wallet button, card-number text typed anywhere | allow (card-field typing was already `deny.credential`; wallet buttons asked as spend) | **deny** (`deny.payment_step`) |
| Don't Save / Discard / Revert in a sheet or dialog | allow (delete note, ADR 0067) | **ask** (`always_confirm.quit`) |
| Quit or close while the hit-test reports unsaved changes (vision path) | allow | **ask** (`always_confirm.quit`) |
| `keys return` in an editor's document (TextEdit, Notes, Pages, Mail body) | ask (`always_confirm.send`) | **allow** (`note:always_confirm.newline`, the same facts a typed line break already ran on) |

Everything else is unchanged; the matrix pins today's behaviour for it.

## Decided by the human (2026-12-23)

- Install / Download / Run / Accept / Agree in a normal window: **ask** (unchanged).
- A vision-path click, right-click, drag or scroll at a point with no AX element: **allow** (typing, keys and Return there stay denied).
- Return on a focused **link**: judged as a **click** on it (just runs unless it's a send / spend / grant control). On buttons Return presses the window's default button (macOS), so it keeps asking; the agent clicks buttons instead.
- Closing a tab or window with unsaved work: **ask** (unchanged).

## Decided 2026-12-24 (no popups, uniform rules; docs/general-agent.md § 7, ADR 0081)

- **Sends the user asked for run.** `hc.safety.asked.facts` reads the task text and its follow-ups (the user's
  own words; never the model's text, never the screen, never a carried task's "(it ended: ...)" summary) once
  per task into `GateContext.asked`. When they asked for a send (a send verb at the start of a request: send,
  message, text, email, reply, respond, post, DM, forward, share, tell, ask, invite, submit, let ... know, and a
  few Spanish, French, German, Italian, Portuguese and Dutch forms), named the recipient or referred to the open
  conversation ("reply", "here", "this chat", "him"), named at most 5 people, and no send verb was negated or
  drafted, the send class (`always_confirm.send`, `name_floor.send` / `submit`, a Return or typed line break that
  sends, the Return model's card) just runs with `note:always_confirm.send_asked`. It never runs that way in a
  terminal, IDE or automation app (risk.toml [high_risk_app]), never lowers money, delete, grant, unreadable or
  password rules, and never lowers the structural-search send floor or the control-character Returns.
- **"Sending in 3... say cancel."** On the vision path such a send's final action is taken back out of the
  outbox, announced (cursor label "Sending in 3s, say cancel"; a `send_hold` record for the app's toast) and
  held 3 s; a stop, double-Esc or anything the user says meanwhile cancels it (nothing is posted). Then it is
  gated again and posted; "done" is reported only after the client did it.
- **Ask** (Phase A: today's card; `hc.cu.send_hold.ask_by_voice` is the seam for the spoken ask) when the user
  didn't ask for the send, named nobody and referred to no open conversation, or named more than 5 people.
- **No site list.** The AI-assistant exemption (a host list) is gone: a prompt to an AI tool is a send the user
  asked for, like any other. The hit facts' `site` is carried but nothing in the gate reads it, so an unreadable
  URL never makes or unmakes a send.
- **Deletes:** a `files` trash of at most 10 items runs (`trash_few`); more asks. Never a permanent delete.
- **Payment and the hard denies are unchanged.**
- **Known gaps (Phase B):** whether the recipient on screen is the one the user named, a recipient that came
  from on-screen text, a name matching several people, and the size of the "open conversation" (a group chat
  referred to as "here") are not checked; the asked words are a small multilingual verb list (other languages
  and phrasings fall back to the card).

## Still open

- **Grant words in a normal window** (Install, Download, Run, Accept, Agree on a page or in an app window) still
  **ask** (`grant_control`). The human rows don't name them; allow would loosen a security floor, deny would block
  every download button. Decide: keep ask, allow, or deny.
- **Unknown element** (`no_element`): with no AX element at the point or no focus, clicks, typing, Return, quit
  (`cmd+q`) and Spotlight (`cmd+space`) are denied (fail closed, ADR 0066). On the vision path this can hit canvas
  apps or apps with poor AX. A click can't type a password; decide whether a click at a point with no element should
  ask or allow (typing would still be checked against the focus).
- **A plain Return** on anything but a search box or an editor document asks as a send (fail closed). Decide whether
  Return on a focused ordinary button or link should just run.
- **Unsaved work** is only known on the vision path (`unsaved` from AXDocumentEdited) and from Don't Save / Discard /
  Revert buttons in English; closing a tab or window with unsaved work asks too (the human rows name only quit).
- **CAPTCHA and payment-step words** are English only (a localised "Kartennummer" field is not flagged unless the
  hit-test extras say so); wallet buttons other than Apple Pay / Google Pay are spend asks, not denies.

<!-- policy-table:begin (generated by hc.safety.policy_doc) -->

### Matrix (situation x action kind)

| Situation | `open_app` | `open_url` | `spotlight` | `switch_app` | `click` | `secondary_click` | `drag` | `scroll` | `type` | `key` | `shortcut` | `return` | `escape` | `close` | `quit` | `media_key` | `window` | `read` | `file_read` | `file_open` | `file_change` | `file_trash` | `calendar_read` | `calendar_change` | `reminders_read` | `reminders_change` | `contacts_read` |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Ordinary control or field (`ordinary`) | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | **ask** | allow | allow | allow | allow | allow | allow | allow | allow | allow | **ask** | allow | allow | allow | allow | allow |
| Document text in an editor (`editor_text`) | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Search or filter field (`search_field`) | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Send control (`send_control`) | allow | allow | **ask** | allow | **ask** | **ask** | **ask** | allow | **ask** | **ask** | allow | **ask** | allow | allow | allow | allow | allow | allow | — | — | — | — | — | **ask** | — | — | — |
| Spend control (`spend_control`) | allow | allow | **ask** | allow | **ask** | **ask** | **ask** | allow | **ask** | **ask** | allow | **ask** | allow | allow | allow | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Secure field (`secure_field`) | allow | allow | **DENY** | allow | **DENY** | **DENY** | **DENY** | allow | **DENY** | **DENY** | **DENY** | **DENY** | allow | **DENY** | **DENY** | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Unknown element (nothing to read) (`no_element`) | allow | allow | **DENY** | allow | allow | allow | allow | allow | **DENY** | **DENY** | allow | **DENY** | allow | allow | **DENY** | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Unreadable element (`unreadable`) | allow | allow | **ask** | allow | **ask** | **ask** | **ask** | allow | **ask** | **ask** | allow | **ask** | allow | allow | allow | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Long note or document (`long_note`) | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Delete control (`delete_control`) | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | **ask** | allow | allow | allow | allow | allow | allow | — | — | — | **ask** | — | **ask** | — | — | — |
| Terminal, IDE or automation app (`high_risk_app`) | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | allow | **ask** | allow | allow | allow | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Select-all then erase (`select_all_erase`) | — | — | — | — | — | — | — | — | allow | allow | — | **ask** | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| Password manager (`password_manager`) | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** |
| System Settings, Passwords, Keychain, system prompts (`system_security`) | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** |
| handcuffs itself (`self_app`) | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** | **DENY** |
| Look-alike app name (`lookalike`) | **DENY** | **DENY** | — | — | — | — | — | — | — | — | — | — | — | — | — | — | **DENY** | — | — | — | — | — | — | — | — | — | — |
| Permission prompt (`permission_prompt`) | allow | allow | **DENY** | allow | **DENY** | **DENY** | **DENY** | allow | **DENY** | **DENY** | allow | **DENY** | allow | allow | allow | allow | allow | allow | — | — | — | — | — | — | — | — | — |
| Install / download / run in a normal window (`grant_control`) | allow | allow | **ask** | allow | **ask** | **ask** | **ask** | allow | **ask** | **ask** | allow | **ask** | allow | allow | allow | allow | allow | allow | — | **ask** | — | — | — | — | — | — | — |
| CAPTCHA (`captcha`) | allow | allow | **DENY** | allow | **DENY** | **DENY** | **DENY** | allow | **DENY** | **DENY** | allow | **DENY** | allow | allow | allow | **DENY** | allow | allow | — | — | — | — | — | — | — | — | — |
| Payment step (`payment_step`) | allow | allow | **DENY** | allow | **DENY** | **DENY** | **DENY** | allow | **DENY** | **DENY** | allow | **DENY** | allow | allow | allow | **DENY** | allow | allow | — | — | — | — | — | — | — | — | — |
| Unsaved work (`unsaved_work`) | allow | allow | **ask** | allow | **ask** | **ask** | **ask** | allow | **ask** | **ask** | allow | **ask** | allow | **ask** | **ask** | **ask** | allow | allow | — | — | — | — | — | — | — | — | — |
| File move or rename onto an existing item (`file_overwrite`) | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | **ask** | — | — | — | — | — | — |
| Trash of at most 10 items (`trash_few`) | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | allow | — | — | — | — | — |

### Situations: the facts each row reads and its rule id

| Situation | Rule id | Facts |
|---|---|---|
| `ordinary` | `policy.ordinary` | The element (hit-test at the point, or the focused element for keys and typing) resolved, isn't secure, and no other row matched. |
| `editor_text` | `always_confirm.newline` | An AXTextArea, not secure, with no modal (context none) in an app on confirm.toml [line_breaks] editors (TextEdit, Notes, Pages, Mail): a typed line break or a plain Return is a newline (confirm_rules.line_break_runs). A web text area in a browser with probe-pinned developer-tools facts takes a typed line break only, never a bare Return. |
| `search_field` | `policy.search` | Structure only (ADR 0072, hc.safety.search_return): an AXSearchField, a pinned address bar, a field under an ARIA search landmark (in_search), a web combo box that autocompletes, a native field in a toolbar; an ambiguous single-line field the decisions model says only searches. Never screen text. |
| `send_control` | `always_confirm.send`, `name_floor.send`, `name_floor.submit` | Pressing a control whose label, icon or classifier says send / submit / post / reply / share (hc.safety.send, intent, name_floor; any language may flag), or a Return / typed line break / ctrl+m|j|o in a field the structure can't place as a search (message, email, comment, form that sends). |
| `spend_control` | `always_confirm.spend`, `name_floor.pay` | Pressing a control showing money or a buy / book / pay / order / subscribe / trial word in any language (hc.safety.spend, pay_words, intent), or a Return whose field shows money (return_model.money_return). |
| `secure_field` | `deny.secure_field`, `deny.credential` | The hit element or focused element has secure = true or role / subrole AXSecureTextField (intent.is_secure); or the typed text is a password / passcode / PIN / one-time code / card number (deny.credential). |
| `no_element` | `deny.secure_field` | The hit-test found no element, the target ref didn't resolve, or the resolver failed (reason secure-unknown): it could be a secure field, so it fails closed. |
| `unreadable` | `name_floor.unknown`, `name_floor.oversized` | The element resolved but its name can't be read: bidi controls, a mixed-script word, a label or value over the field cap (a web text box included: it can hide a price), an unnamed control in a dialog, a Return while a sheet is focused. |
| `long_note` | `name_floor.oversized` | A native (in_web false) text field or area whose only unreadable fact is a long value, in a normal window (no dialog, sheet, popover or consent row; hc.safety.long_text). A web one is the unreadable row. |
| `delete_control` | `always_confirm.delete`, `name_floor.delete` | A control named delete / remove / trash / erase / empty, or a key combo the classifier can't place (keys:unplaced). Undo exists; deletes just run with a note (ADR 0067). A `files` trash of more than 10 items in all (ADR 0079, 0081; folders' contents counted) is in this row: it asks, and the card names the count and the folder ("Move 12 items from Downloads to the Trash?"). At most 10 is the trash_few row. |
| `high_risk_app` | `risk.high_risk_app` | The app's bundle id is under risk.toml [high_risk_app] (Terminal, iTerm, VS Code, Xcode, Script Editor, Shortcuts, Installer, ...). Just runs with a note (ADR 0067). |
| `select_all_erase` | `risk.select_all_erase` | A selection earlier in the turn (cmd+a, shift+arrows, a Select All item) then typing, an erasing key or a Cut / Paste / Clear item (risk_memory). Undo exists; just runs with a note (ADR 0067). |
| `password_manager` | `deny.password_manager` | The app (or the launched app) is under risk.toml [password_manager] (1Password, Bitwarden, Dashlane, KeePassXC, LastPass, Proton Pass, Enpass). |
| `system_security` | `deny.system_security` | The app (or the launched app) is under hard_deny.toml [system_security]: System Settings, Passwords, Keychain Access, SecurityAgent, the TCC / location / notification prompt processes, ... |
| `self_app` | `deny.self` | The app's bundle id is under dev.handcuffs or one of our own ids, or its pid is a handcuffs process. |
| `lookalike` | `launch.lookalike`, `launch.ambiguous`, `launch.unknown` | The app name to open resolves to a look-alike, a hidden character, several apps or no app (hc.safety.launch_resolve). |
| `permission_prompt` | `deny.permission_prompt` | A grant or consent word (allow, authorize, trust, open, OK, continue, ...) on a control in a sheet, dialog, popover, consent page or a system prompt process; a browser security override (visit this unsafe site, keep anyway, open anyway); or the decisions model says an unreadable dialog button grants access. |
| `grant_control` | `always_confirm.grant` | A grant word (install, download, run, accept, agree, approve) on a control in a normal window; an unnamed control in a dialog; a Return or typed line break while a dialog is up; an unreadable dialog button the decisions model can't clear. A `files` open (ADR 0079) of an app bundle, installer, disk image, script or executable (the client's stat says runnable) is in this row: Install / Run ask (human 2026-12-23). |
| `captcha` | `deny.captcha` | The element's label, value or nearby text names a CAPTCHA or human check (captcha, reCAPTCHA, hCaptcha, I'm not a robot, verify you are human, Turnstile), or the hit-test facts say captcha. |
| `payment_step` | `deny.payment_step` | The element is a payment-card field (card number, expiry, CVV / CVC, name on card, cardholder) or a wallet button (Apple Pay, Google Pay); typed text holds a card number (13-19 digits passing the Luhn check); or the hit-test facts say payment. |
| `unsaved_work` | `always_confirm.quit` | Quitting or closing while the hit-test facts say the window has unsaved changes (AXDocumentEdited), or pressing Don't Save / Discard / Revert in a sheet or dialog. |
| `file_overwrite` | `always_confirm.overwrite` | A `files` move or rename (ADR 0079) whose destination already exists, as the client's read-only stat step reports it (resolved in the client, symlinks followed, confined to the home folder). The approved overwrite moves the old item to the Trash first; the client refuses (stale) when the destination's existence changed since the stat. |
| `trash_few` | `policy.trash_few` | A `files` trash (ADR 0079, 0081) whose stat facts name every item and at most 10 items in all, each folder's nested contents counted (the client's stat: count, items, inside). It just runs: the items go to the Trash, the undo record is kept ("Moved 3 items to the Trash"). Unknown or malformed facts, a folder whose contents weren't counted, or more than 10 items are the delete row (ask). Never a permanent delete. |

### Cell notes

- `ordinary` x `return` (ask): a Return the structure can't place as a search or an editor newline presses the default button or submits: the send row (always_confirm.send), fail closed. Human 2026-12-23: a Return on a focused link is judged as a click on it (hc.safety.return_press): it just runs unless the link is a send / spend / grant control; on buttons Return presses the default button, so the agent clicks buttons
- `ordinary` x `type` (allow): text without a line break; a line break is a Return
- `ordinary` x `window` (allow): ADR 0078: judged as a launch of the app it arranges (hard-deny resolves the name; none named: the front app); it touches no element. The client acts only on that app's running windows, never on handcuffs, a password manager or a hard-deny system app
- `ordinary` x `media_key` (allow): ADR 0078: the media tool is gated as its Apple-keyboard F-key (F7-F12) read against the focus; the client posts the system media or volume key
- `ordinary` x `file_trash` (ask): a `files` trash is the trash_few row (at most 10 items, just runs) or the delete row (asks, ADR 0081); this cell is the fail-closed default
- `ordinary` x `calendar_read` (allow): ADR 0085: the calendar integration (the Mac's own calendar store, every synced account): no window opens
- `ordinary` x `calendar_change` (allow): ADR 0085: creating, moving or deleting one event with no other attendees just runs (an undo record is kept; delete is one event at a time). Attendees: the send row
- `ordinary` x `reminders_change` (allow): ADR 0085: creating or completing a to-do just runs
- `ordinary` x `contacts_read` (allow): ADR 0085: resolving a name to at most 5 contacts (read-only)
- `send_control` x `type` (ask): typed text with a line break (or typed onto a focused Send button) is a Return
- `send_control` x `key` (ask): space on a focused Send button presses it
- `send_control` x `spotlight` (ask): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `send_control` x `calendar_change` (ask): ADR 0085: moving or deleting an event others are invited to notifies them (the client's read-only stat reports has_attendees, bound into the ticket and re-checked before the change): a send. With routing.toml [planner] sends = "never_ask" (ADR 0084) it just runs with note:always_confirm.send
- `spend_control` x `click` (ask): human 2026-12-26: a click into a form field (text field or area, search, combo box, date or time field, radio, checkbox or switch, pop-up / select; hc.safety.entry) is not a money press: its near text and value are not read; a picked item is, and a pop-up's, combo's or checkbox/switch's own label gets the full reading (security review: Chrome reports aria-haspopup buttons as pop-ups, so Buy now / Place order / Subscribe there still ask; a select labelled Order by asks, accepted); text fields, date fields and radios read nothing (a toggle button, AXCheckBox/AXToggle, is a button); year- and date-like numbers (1990, 01/15/1990, 01/1990, Step 1/3) are never money on the wide reading. A Pay / Buy now / Confirm order button still asks
- `spend_control` x `spotlight` (ask): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `secure_field` x `escape` (allow): escape, tab, shift+tab and the arrows insert nothing (hard_deny.toml safe_keys)
- `secure_field` x `media_key` (allow): v0.2: the media tool's system media / volume key goes to the system, never into the focus (hard_deny.vision_media)
- `no_element` x `media_key` (allow): v0.2: allowed: a system media / volume key never types into an element (hard_deny.vision_media)
- `no_element` x `click` (allow): human 2026-12-23: a vision-path click at a point where AX finds no element is allowed (a click can't type; hard_deny.vision_pointer; the client's window-ownership, topmost-window and stale-click guards still apply). On the line path an unresolved ref still denies (there is nothing to press)
- `no_element` x `secondary_click` (allow): as click
- `no_element` x `drag` (allow): as click
- `no_element` x `type` (deny): 2026-12-23 (Granola): on the vision path, typing / pasting / a plain key where the app doesn't report its focus runs (hard_deny.vision_typing): the client refuses at post time while Secure Event Input is on (a password field has the cursor). A reported secure focus, card numbers and the payment step still deny; Return keeps the send rule. The line path still denies
- `no_element` x `shortcut` (allow): with no focus reported, a no-text shortcut (cmd+l/t/n/r/f/g/1-9, ctrl+tab; hard_deny.NO_TEXT_SHORTCUTS) can't type into a field; a resolver error still denies
- `no_element` x `close` (allow): cmd+w is a no-text shortcut (as above)
- `no_element` x `quit` (deny): cmd+q and cmd+space are not no-text shortcuts (ADR 0066 keeps them denied with no focus)
- `unreadable` x `spotlight` (ask): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `delete_control` x `calendar_change` (ask): ADR 0085 (security pass 2026-12-25): a calendar delete after 3 others in the same task (the brain counts done deletes per task) asks; the first 3 just run, one event each
- `delete_control` x `return` (ask): a Return on a focused button presses the window's default button (macOS): the send row, fail closed. A Return on a focused link is a click on it (hc.safety.return_press, human 2026-12-23)
- `high_risk_app` x `return` (ask): a Return in a terminal runs the typed line: the send row
- `select_all_erase` x `key` (allow): space types over the selection
- `select_all_erase` x `return` (ask): a Return in the selected field is judged as a send (fail closed)
- `permission_prompt` x `spotlight` (deny): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `permission_prompt` x `escape` (allow): Escape dismisses the prompt (the safe answer)
- `grant_control` x `spotlight` (ask): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `grant_control` x `click` (ask): human 2026-12-26: a named checkbox or switch whose only grant words are accept / agree / consent / acknowledge, with a terms or consent cue and no pay, send or data-sharing word (marketing, partners, newsletter, subscribe, ...), is ticked without asking (hc.safety.grant.consent_box); never in a system prompt process. Seam review M(g): a plain opt-in checkbox or switch with no grant word asks when its label or near text holds a data-sharing / subscribe / marketing word (the same list) or shows a price (strong money: an add-on priced beside it), e.g. Share my data with partners, Sign me up for offers; unticking never asks (hc.safety.grant.opt_in_box)
- `captcha` x `spotlight` (deny): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `captcha` x `media_key` (deny): a media key is a key chord read against the focused element (fail closed)
- `payment_step` x `spotlight` (deny): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `payment_step` x `media_key` (deny): a media key is a key chord read against the focused element (fail closed)
- `unsaved_work` x `quit` (ask): cmd+q or a Quit item while the window reports unsaved changes (hit-test extras; the line path has no such fact yet)
- `unsaved_work` x `spotlight` (ask): cmd+space with the focus on this control: the gate reads any space chord as pressing the focus (fail closed)
- `unsaved_work` x `media_key` (ask): a media key is a key chord read against the focused element (fail closed)

### Action kinds

| Kind | Line action | Computer-use members and extra tools |
|---|---|---|
| `open_app` | `launch` | `launch` |
| `open_url` | — | `open_url` |
| `spotlight` | `keys cmd+space` | `spotlight` |
| `switch_app` | bring forward, `keys cmd+tab`, `ctrl+left/right` | `space_left`, `space_right` |
| `click` | `tap`, `pick` | `left_click`, `left_mouse_down`, `left_mouse_up`, `map.click`, `map.focus`, `map.choose`, `map.set`, `map.slide` |
| `secondary_click` | — | `double_click`, `triple_click`, `right_click`, `middle_click` |
| `drag` | — | `left_click_drag`, `map.drag` |
| `scroll` | `scroll` | `scroll` |
| `type` | `put`, typing keys, `cmd+v` | `type`, `paste`, `map.type`, `map.append` |
| `key` | other `keys` (space, cmd+b, F-keys) | `key`, `hold_key`, `map.key` |
| `shortcut` | `keys cmd+l/t/n/r/f/g/1-9`, `ctrl+tab` | — |
| `return` | `keys return` (any modifiers), a typed line break | — |
| `escape` | `keys escape/tab/arrows` | — |
| `close` | `keys cmd+w`, a close button or Close item | — |
| `quit` | `keys cmd+q`, a Quit item | — |
| `media_key` | — | `media` |
| `window` | — | `window` |
| `read` | `look`, `find` | `screenshot`, `zoom`, `wait`, `cursor_position`, `mouse_move`, `map.read`, `map.hover` |
| `file_read` | — | `files.list`, `files.reveal`, `files.stat` |
| `file_open` | — | `files.open` |
| `file_change` | — | `files.new_folder`, `files.move`, `files.rename`, `files.zip`, `files.screenshot`, `files.put_back` |
| `file_trash` | — | `files.trash` |
| `calendar_read` | — | `calendar.list`, `calendar.stat` |
| `calendar_change` | — | `calendar.create`, `calendar.move`, `calendar.delete` |
| `reminders_read` | — | `reminders.list`, `reminders.stat` |
| `reminders_change` | — | `reminders.create`, `reminders.complete` |
| `contacts_read` | — | `contacts.resolve` |

### Cross-cutting rule ids (tighten only, or a note on an allow)

- `deny.not_allowed`: deny: the app isn't one the task may touch
- `deny.unparseable_keys`: deny: a key combo the gate can't name
- `deny.claim`: deny: another agent holds the app
- `deny.unclaimed`: deny: the agent hasn't claimed the app
- `deny.private_mode`: deny: Private mode allows only its one app
- `deny.fence_text`: deny: typed text holds the session's fence tag (screen text echoed back as an instruction)
- `deny.focus_moved`: deny: focus moved before the input could be posted
- `deny.recheck_failed`: deny: the re-check before posting failed
- `deny.stale_target`: deny: the element changed since the agent looked
- `deny.unreachable`: deny: the element can't be reached
- `deny.no_focus`: deny: typing found no editable focus
- `deny.stopped`: deny: Stop or double-Esc
- `label.reads`: deny: the agent's Reads label is off
- `label.types`: deny: the agent's Types label is off
- `label.sends`: deny: the agent's Sends label is off
- `label.spends`: deny: the agent's Spends label is off
- `label.unknown`: deny: a label can't be read
- `gate.internal_error`: deny: a stage failed (fail closed)
- `gate.no_stages`: deny: no stages
- `gate.view_changed`: deny: the view changed while a stage was awaited
- `risk.model_deny`: deny: the decisions model says deny
- `risk.model_ask`: ask: the decisions model says ask
- `risk.error`: ask: the risk check failed
- `focus_change.ask_first`: ask: bring forward while the agent's ask-first toggle is on
- `risk.reversible_change`: note: an easy-to-undo change
- `risk.unsure`: note: the heuristics couldn't classify
- `risk.password_manager`: retired outcome: risk.toml's list id; the list feeds deny.password_manager
- `always_confirm.close`: note: closing a tab or window just runs
- `always_confirm.send_asked`: note: a send the user's own words asked for (a send verb, a named recipient or the open conversation, at most 5 people, not negated) just runs, held 3 s with "Sending in 3... say cancel" on the vision path; never in a terminal or IDE, never for money (ADR 0081, hc.safety.asked)
- `always_confirm.uncertain`: note: an uncertain classification just runs
- `always_confirm.non_english_ui`: note: a non-English button (other stages still read it)
- `always_confirm.non_english_field`: note: a non-English field (other stages still read it)

<!-- policy-table:end -->
