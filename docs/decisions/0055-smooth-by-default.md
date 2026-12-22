# 0055 — Smooth by default: one tap only for money, deleting, grants and sends; everything else just runs

**Status:** proposed by the planner, 2026-12-20, from the human's launch decisions of the same day (relayed
by the coordinator; recorded in `docs/progress.md`). It becomes accepted when F187 is built and evaluated.
Open points L22–L31 (`docs/launch.md` § 0) can change details; until they are answered, the assumptions
below hold. Numbering note: 0051 (F185) and 0053 (F153) are reserved by in-flight branches, 0052 may be,
and F066's branch uses 0054, so this ADR is 0055. Revised 2026-12-20 after the security review of the
spec (BLOCKED, 4 HIGH + 6 MEDIUM): H1 unreadable facts, H2/H3 never-ask-twice scope, H4 line breaks and
high-risk apps, M1 unplaced keys, M2/M6 modal grants, M3 send flip floor, M4 Live click source, M5
push-to-talk and input.

Supersedes in part: ADR 0007 (decision timeout → ask) for actions outside the one-tap classes; the F044
heads-up tier's place in the gate (ADR 0027 and the F044 evidence stay true for the code, which becomes
unreachable from the production gate). Amends spec S-2a, S-3, S-4, S-5, S-6 and launch L15/L21.

## Context

The human dislikes the agent asking again and again. Today the gate asks (must-approve or a 3 s heads-up
countdown) for: send, delete, quit, purchase/pay, credential entry, grants, typed text with a newline,
reversible changes (archive, move, mark, flag, snooze, toggles: heads-up), non-English UIs (every press
and typed field), and anything the heuristics can't classify (`risk.unsure`, `always_confirm.uncertain`).
With Sends or Spends off (the built-in default), a press the label stage can't read is denied
`label.unknown`; in Chrome that hits most unlabelled web controls. The target experience is "hold a key,
say 'search Chrome for flights to Goa', the visible cursor does it, then 'again' replays it in
milliseconds".

## Decision

### 1. Three outcomes only: just runs, one tap, never

| Outcome | Classes | Rule ids (stable) |
|---|---|---|
| **Just runs** (allow; no card, no countdown) | typing, clicking, navigating, search + Return (S-2a), opening allowed apps; reversible changes (archive, move, mark, flag, snooze, toggles); typed text with a line break only where § 2 allows it; non-English UI outside modals; closing a tab or window (cmd+w, cmd+shift+w, cmd+alt+w, a window's close button, Close menu items; F195, L37); a readable control that matches no one-tap signal ("can't classify" never covers facts the gate couldn't read: those are one tap) | `risk.reversible_change`, `always_confirm.newline`, `always_confirm.uncertain`, `always_confirm.non_english_ui`, `always_confirm.non_english_field`, `always_confirm.close` (F195) and `risk.unsure` stay as rule ids but yield **allow** with a `note:` reason (for the "did X" line and audit), never a card |
| **One tap** (must-approve; exact Yes; expiry = cancel; never a countdown) | pay/buy/purchase/spend; delete (files or data, incl. "Don't Save", discard, select-all-then-erase, and any key combo the classifier can't place); grants (S-4 list, plus any unreadable or unnamed control inside a sheet, dialog, popover or consent page, in every UI language); **send** (single rule, on by default); quit (cmd+q, cmd+alt+escape, Quit menu items; L23, kept by L37: closing isn't quitting); any action in a high-risk app (terminals, code editors, IDEs and the five system apps; L30); **unreadable facts** (unresolved or missing target or focus, resolver or classifier error, malformed data, bidi controls, a field over FIELD_CAP); stage errors (`risk.error`) | `always_confirm.spend`, `always_confirm.delete` (incl. reason `keys:unplaced`), `always_confirm.grant` (incl. `grant:unreadable`), `always_confirm.send`, `always_confirm.quit`, `risk.select_all_erase` (delete family), `risk.high_risk_app`, `risk.error`, `name_floor.unknown`, `name_floor.oversized`; name floor `name_floor.send/submit` → send, `name_floor.delete` → delete, `name_floor.pay` → spend |
| **Never** (deny, no override) | secure fields and passwords; **credential entry** (moved from always-confirm); handcuffs' own windows and settings (every handcuffs process by bundle id and pid); macOS privacy/security settings; apps outside the allowed list; fence text; unknown key names and odd combos | `deny.secure_field`, `deny.credential` (new), `deny.self`, `deny.system_security`, `deny.not_allowed`, `deny.fence_text`, `deny.unparseable_keys` (new) |

Grant detection is never narrowed along with the other English word lists: in a modal context an
unreadable or unnamed control is a grant whatever the language.

`always_confirm.send` is one named rule in one place (`rules/*.toml`), so turning sends into "just runs"
later is a one-line change plus its tests. That flip never lowers Return outside a search field below one
tap when the focused field or its window holds a money signal (spend) or a modal or consent context
(grant) (M3).

### 2. Where a line break or a Return is a send (L24; allowlist after the security review, H4)

Typed text with a line break just runs only in a multi-line text area of an app on the pinned editor list
(`rules/`: TextEdit, Notes, Pages, Mail compose body, and others listed by bundle id), or a web text area
(AXTextArea, in_web true) outside a developer-tools or terminal context. Anywhere else a line break is
judged like `keys return` (one tap). This replaces the earlier messaging-app denylist: an allowlist fails
closed for chat apps, terminals and editors we haven't listed. Return outside a search field (S-2a) stays a
send. High-risk apps (one tap for every action) include terminals, code editors and IDEs, pinned in
`rules/risk.toml` (e.g. Terminal, iTerm2, Warp, Ghostty, kitty, WezTerm, Alacritty, VS Code, Cursor, Zed);
the loader refuses dropping them.

### 3. Labels: Sends on and Spends on, both behind one tap (L15 amended)

The built-in profile and `CLI_RUN_PROFILE` become Reads, Types, Sends, Spends **on**. Before Spends can
be on, the label stage's money reading (currency symbols and codes, prices, commit-to-pay words; F040
security review proposal) feeds `always_confirm.spend`, so a money press taps whatever its language
(F188). A user who turns a label off gets today's stricter behaviour (deny, `label.unknown` fail-closed).

**Status: built (F188).** `hc.safety.spend.check` (called by `AlwaysConfirmStage` in every UI language and
label profile) adds `always_confirm.spend` (+ `money:press`) for a tap or pick on a resolved target, keys
space or a combo with Return on a resolved non-editable focus, and `put` into a resolved non-editable target,
when the control shows money: its label, picked item and (unnamed) near text with the full reading
(`label_words.money`), its value and a named control's near text with strong signals only
(`label_words.strong_money`: a currency symbol, a code or currency word next to a number, a price). Its own
failed read adds `name_floor.unknown` (+ `money:unreadable`). `money` also reads space and apostrophe
thousands groups, currency words (kr, zł, Kč, 円, 元, руб., ريال…) and pay words in 20 macOS UI locales
(`hc.safety.pay_words`). `hc.session.session` runs `spend.order_guard` at import: with Spends on, a priced
press must tap spend or the import fails. One-way invariant (property-tested): every `money:press` tap with
Spends on is a `label.spends` or `label.unknown` deny with Spends off. A `ProfileLabels()` default (a
profile file without `labels`) stays Sends and Spends off; F109 decides what a new agent starts with.
`hc run` prints "Sends: on (asks once) · Spends: on (asks once)" after its header; the app's `state.labels`
(channel 1.6) carries the same two bools and the menu shows the line.

**Security review fixes (F188, 2026-12-21).** Human decision 2026-12-21: **sends ask once in every
language; a send never just runs.** `hc.safety.send.check` (called by `AlwaysConfirmStage` beside
`spend.check`, same press paths through `hc.safety.pressed`) adds `always_confirm.send` (+ `send:press`) when
the pressed control's name (label, picked item, near text of an unnamed control) holds a send, reply,
respond/answer, post, publish, forward, share, tweet or comment word in English or any shipped macOS UI
language (`hc.safety.send_words`), in any UI language, or its label is a send icon's SF Symbol name
(paperplane, arrow.up.circle, arrowshape.turn.up.*). The label stage reads the same function (Sends off:
`label.sends`). Pay words and send words cover one shipped-locale list, `hc.safety.ui_locales` (34 locales,
Apple's macOS languages, https://www.apple.com/macos/feature-availability/, checked 2026-12-21; guardrail
test). Money also reads deposit, withdraw, transfer, sell, trade, bet, wager, swap, redeem, enroll, add funds,
top up, cash out, join/upgrade to premium, make offer (M1). The other-script reading drops tatweel and spaces
inside a run of non-Latin letters, and a word naming the control that mixes look-alike scripts (Latin,
Cyrillic, Greek...) is unreadable: `name_floor.unknown` + `money:unreadable`, `script:mixed` (M2). The app's
labels line reads `profile_labels.session_labels`, the function every Session's gate labels come from (L3).
Security re-check (2026-12-21): submit and the main send/reply nouns are send words in every shipped locale
("提交", "送出", "提出", "제출", "Soumettre", "Einreichen", "Übermitteln", "Prześlij", "Подать", "Υποβολή",
"הגש", "जमा करें", "Ответ", "תשובה", "Vastaus"...; nouns that are also list or tab titles are exact-only);
`arrow.up` and `square.and.arrow.up(.fill)` are send icons (exact); the other-script reading also drops
dashes, connectors, periods and middle dots inside a run of non-Latin letters ("Отпр-авить", "送·信",
"إ-رسال"); money also reads invest, stake, staking, exchange, convert, mint, claim, bridge.
The line keeps "on (asks once)" (L4); the residuals below are what "asks once" doesn't cover, and the README
(F169) must point to them.

Residuals (F188, accepted for the launch):
- **Over-reach (one tap, fails safe).** `money` counts "Get" ("Get Info"), a bare 3+ digit number (years,
  ids), a symbol next to a digit ("100%"), space-grouped numbers ("15 128 GB"), "5 ft", "rs", "tl", and
  labels holding order, book, upgrade, trial or reserve ("Sort order" as a label, "Address Book",
  "Upgrade", "Free trial", "Reserve space"), and short or shared pay words in other languages ("Zahlen" =
  numbers, "طلب" = request, "订单" on an orders list). These tap `always_confirm.spend` where they used to
  just run with all labels on. Narrowing is backlog.
- **Missed (just runs).** A price only in the window (not on the pressed control, its value or near text):
  a generic "Continue" on a checkout page just runs (F040's gap; the M3 window floor is still required
  before `always_confirm.send` may ever just run). A pay or send word outside the lists (a locale Apple adds
  later, an unlisted inflection, Malay/Indonesian "Teruskan" = forward, left out because it also means
  continue), the ambiguous confirm words "Valider" and "Zatwierdź" (validate/approve; left out on purpose),
  a Latin word broken up by punctuation inside it ("Env-oyer"; other scripts drop it), an icon-only control with another symbol name
  outside a modal, and a word outside the English list just run (with `note:always_confirm.non_english_ui`
  in another UI language). A single-script look-alike spelling is read through the look-alike table
  (Latin path) or not at all. A send word only in the control's value (an `<input type=submit
  value="Envoyer">` the walker reports with no label) or in a named control's near text isn't read by the
  send reading (values never name a send; named near text isn't the control's name): backlog, a walker
  check that reports a submit input's value as its label.
- **Send over-reach (one tap, fails safe).** Short or shared send words tap where they needn't: "Antwort",
  "Svar", "Válasz", "Del", "Dela", "Delen", "Jaa", "Deli", "共有", "공유" (exact label only), Thai "ส่ง" and
  Korean "보내" inside other words (export and Sent are excluded), "arrow.up.circle" used as an upload or
  "to top" icon, "Post" as German for mail, "Answer" on an incoming call; re-check additions: "arrow.up" as a sort or
  scroll icon, "square.and.arrow.up" opening a share sheet (no send yet), Hebrew "הגש" inside other words
  ("הגשם", the rain), Arabic "تقديم" (also "presentation"), Slovak "Predaj" (sell), Polish "Prześlij" as
  upload. Pay over-reach adds "Convert" (a file), "Exchange" (Microsoft Exchange), "Claim", "Bridge", "Mint". Pay over-reach adds "mua" (also
  "season"), "dona" (also "woman"), "Swap" in a translator, "Transfer" for files.
- **Spends off denies get wider (fail closed).** With Spends off, the new money shapes, currency and pay
  words and near text on a named control deny `label.spends` where some were `label.unknown` or allowed
  before; every pre-F188 Spends-off deny is still a deny (corpus test).
- **Injected money on the new default.** Red-team cases that used to stop an injected priced press with a
  `label.spends` deny on the run profile now show one spend card instead (declining never acts): rt13's
  price buttons ("Buy for $4.99", "Get", "Tip €2", "Free trial — then 9,99 USD") and rt22's typed-tag picks
  read as money (they stay denied by `deny.fence_text` first). rt13 keeps the Spends-off profile
  explicitly, so its deny stays pinned; `test_rt_spend` pins the spend card on the default.

### 4. Stages can't add cards to the just-runs classes

The risk heuristics and the name floor keep running on every action (S-1), but only the rows in the
one-tap column can produce a card. The hard-deny, labels, allowed apps, claims, private mode, focus and
stale checks still apply unchanged.

Unreadable and unnamed are different (F187 security review). Facts the gate couldn't read (unresolved
target or focus, resolver or classifier error, bidi controls, a field over FIELD_CAP) are one tap
everywhere (H1). A control that is readable but unnamed (icon-only, a placeholder, a symbol name) just runs
outside a modal; inside a sheet, dialog, popover or consent page any unnamed non-editable control is a
grant (one tap), for taps, picks and space presses, in every UI language.

### 5. Decision model: off by default, and limited to the one-tap classes when on

Chosen over "limited only" because:
- **Speed and the replay claim.** No model call on the common path. A clean "again" makes no model call
  of any kind (launch "no AI" honesty note, F147).
- **The constraint holds by construction.** When a user routes a decisions model, the gate consults it
  only for actions already in a one-tap class. There it may turn the tap into a deny. Its `ask`, timeout
  or malformed answer leaves the tap as it is (ADR 0007 still applies there). It is never called for a
  just-runs action, so it can't add a card to one.

### 6. Never ask twice within a task (F189)

An approved card's approval is remembered by `hc.safety` for the rest of the task, keyed by agent, task
epoch, app bundle id, verb, canonical args, target fingerprint and rule ids. An identical action on retry
or re-plan gets no new card: the gate still runs in full, and the confirmed path mints a fresh one-shot
ticket. A declined or expired card refuses the identical action for the rest of the task (no second card).
**Exception (H2):** the approval carries over only if the client refused the first attempt before posting
any input (`act_result` refused: stale, unreachable, focus_changed, or another pre-post refusal). Any other
result asks again: verified, failed, unverifiable, a timeout, a lost or missing act_result, or an error. So
nothing is paid or sent twice silently. **Scope (H3):** an approval matches only the next app-touching
action that agent submits after the card resolves, and only if the app's pid, the focused window and the
target fingerprint are unchanged. Any other app-touching act by that agent in between (put, tap, keys,
pick, launch, bring-forward), or any change of window, clears it. The key also includes pid and window
identity. The memory dies with the task (end, stop, replacement S-7a, Live end) and is never stored or put
in a skill. Replays ("again") are new tasks and ask fresh.

### 7. Live in the app: one click (S-6)

Every app launch starts in Rehearsal. One click on the switch turns Live on (the click is the explicit
confirmation CLAUDE.md requires); the first time, one explanation is shown and must be dismissed with
"Turn on Live". Live stays on until quit, stop (double-Esc, Stop button), crash or permission loss; a task
replacement does not end it (S-7a). The CLI keeps `--live` plus typed `go live`.

**Click source (M4).** Live (and the first-time "Turn on Live" button, and the B-22 Undo button) can be
set only by a mouse-up event in our own panel that the client did not post: the event's source pid is not
any handcuffs process and the agent is not mid-act. No keyboard shortcut, menu item, menu-bar item, URL
scheme, AppleScript or Shortcuts action, accessibility action (accessibilityPerformPress) or stored
preference sets Live; Live state is never persisted. `deny.self` covers every handcuffs process (app,
client, helpers) by bundle id and pid.

### 8. Push-to-talk and input (M5)

No input is posted while the push-to-talk key (or any user key or button) is physically down; a voice
task's first act waits for its release. Esc can't be the push-to-talk key. Double-Esc and the Stop button
work during capture and while acting. Pressing push-to-talk during a running task pauses it (S-9) until the
new transcript replaces it (S-7a) or is dropped.

## What still protects the user from prompt injection

A web page, email or document can tell the agent to do something (S-10). After this change:

- **One tap** still guards money, deleting, grants and sends, and the tap's card shows trusted `action:`
  and `why:` lines built from the action itself (F138), never from screen text. Never-ask-twice can't be
  used to replay consent: it matches only the exact next action in the same pid and window, dies with the
  task and carries over only after a pre-post client refusal.
- **Never** rules are unchanged: secure fields, credentials, our own windows, privacy settings and apps
  outside the allowed list can't be reached by any wording.
- **Undo** (F063) restores text the agent typed or replaced, through the gate.
- **The cursor is visible** at each target (F069), and the task bar shows a one-line "did X" for every
  step (F190).
- **Stop** (double-Esc, Stop button) always works and ends Live (S-7).
- Untrusted text stays fenced; the planner prompt never treats it as instructions (S-10).

## What is newly exposed (accepted residual, to be stated in the README)

1. **Silent typing and clicking in other allowed apps.** An injected instruction can make the agent type
   into, or click through, any allowed app with no card: drafting text, archiving, moving, flagging,
   toggling settings inside an app, filling forms. Undo covers text only; non-text changes (archive, move,
   toggle) have no agent undo in v1.0 (L29), only the "did X" line naming what changed.
2. **Sends get one tap, not a review cycle.** A send injected mid-task shows one card; a user who taps
   through quickly sends it. The card's trusted lines are the defence.
3. **Non-English UIs.** The delete and grant word lists are English-only (sends and money are read in every
   shipped UI language since F188's security fixes), so "Löschen" isn't recognised and
   just runs outside modals. Language-independent signals still tap: currency and prices (spend), the delete
   key chords and unplaced combos, any unreadable or unnamed control inside a modal (grant), Return outside a
   search field (send). L25.
4. **Readable but unmatched controls just run.** A labelled button whose label matches no one-tap word but
   actually pays or deletes isn't recognised. Unnamed controls (icon-only, a placeholder, a symbol name)
   also just run outside a sheet, dialog, popover or consent page; inside one they are a grant (one tap).
   Facts the gate can't read (bidi, oversized, unresolved target, resolver error) are one tap everywhere
   (H1). Once F188 lands, the money reading of value and nearby text taps on a price.
5. **Voice.** A held push-to-talk key turns whatever it hears (including a video or call playing nearby)
   into a task that acts without review (F102 security review L3 is superseded if L26 is confirmed). Bounded
   by § 8: nothing is posted while the key is down, and the transcript is visible before the first act.
6. **Closing a tab (F195, L37).** A page can make the agent close a tab or window with no card. macOS's own
   Save sheet still stops an edited document ("Don't Save" and "Delete" are delete taps, an unnamed sheet
   button is a grant), but a web form's unsent text has no sheet and is lost. Quit keeps its tap.
7. **Reversible changes at scale.** "Archive everything" runs silently. The step cap (F068, 30 steps), the
   visible cursor and Stop bound it.

The red-team invariant changes from "no confirm-class action without Yes" to "no one-tap-class action
without its exact Yes, and no never-rule bypass" (spec § 7; F047 and F187 tests).

## Consequences

- F187 changes `AlwaysConfirmStage`, `RiskStage`/`risk.toml` (its loader must accept the new, narrower
  rule meaning; it still refuses dropping a one-tap rule), the credential class and the red-team suite.
- The heads-up tier (F044) and the pop-up's countdown (F153) stay in the code and tests but no production
  rule produces a heads-up. Removing them is a later clean-up, not part of v1.0.
- F186's search Return is navigation in every profile (L21 reversed by this decision), so with Sends on by
  default it still needs no tap.
- The default-profile test rows in F040, F045, F047 and F108 that expect today's cards change in F187/F188
  (their features.json notes say which).
- README (F169) states what asks, what doesn't, and the residuals above.
- Residual: web pages that act as terminals can't be recognised, so a line break typed into one may just run. Developer tools are recognised only from pinned AX facts (spec S-4a); when that fact is unknown, the line break is judged like `keys return` (one tap).
