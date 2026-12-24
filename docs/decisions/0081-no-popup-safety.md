# 0081 No-popup safety, uniform rules (Phase A)

Status: accepted, 2026-12-24 (human direction docs/general-agent.md § 2, § 7, § 10 Phase A; realtime § 4.4).
Built without a security review; **this ADR changes the gate and needs one** (general-agent.md § 10).
Extends ADR 0067, 0072, 0074; replaces ADR 0080 item 3 (AI-assistant prompts).

## Decision

1. **The user's own words decide a send.** `hc.safety.asked.facts` (pure) reads the task text and its follow-ups
   into `AskedFacts` (asked_send, named, here, recipients, question). `hc.session.heard.hear` stores it in
   `GateContext.asked` (a registered context store site: `replace(ctx, asked=...)` only), at task start
   (`run_turn`) and when the vision loop takes follow-ups. The model never sets it; screen text never reaches
   it; a carried task's model summary ("(it ended: ...)") is cut off before reading.
2. **The send class just runs when `asked.send_runs`** (asked for a send, recipient named or the open
   conversation referred to, at most 5 people, nothing negated or drafted): `always_confirm.send`,
   `name_floor.send` / `submit`, a Return / typed line break that sends, and the Return model's card become
   `note:always_confirm.send_asked` (`hc.safety.asked_gate.send_runs`). Not in a terminal, IDE or automation app
   (risk.toml [high_risk_app]); never for money (the spend card is re-added on a money Return); the strict send
   floors (structural search Return with send/money words, ctrl+m/j/o, typed control characters), unreadable
   facts, grant, delete, password, CAPTCHA and payment rules are untouched.
3. **"Sending in 3... say cancel"** (`hc.cu.send_hold`): on the vision path the ready input of an asked send is
   discarded from the outbox (a ticket lives 2 s), announced (cursor label; a `send_hold` JSON record
   `{event, agent, app, ms}` that the app can show as a toast: proposed app-channel progress kind `sending`, not
   wired yet), held 3 s; a stop / double-Esc or a queued follow-up cancels (the step answers "Not sent: ..."),
   else the step is gated again (fresh decision and ticket) and posted. Nothing says "Sent" before the client
   reports done. An app's own undo is not assumed.
4. **Ask** (Phase A: the card; `send_hold.ask_by_voice` returns None, the seam for the spoken ask) when the user
   didn't ask for the send, named nobody and no open conversation, or more than 5 recipients / a group word.
5. **Uniform rules: the AI-assistant host list is removed** (`hc.safety.assistants`, `always_confirm.send_assistant`).
   A prompt to an AI tool is a send the user asked for ("ask ChatGPT ..."), judged like any other. The protocol's
   `hit_facts.site` stays (carried in `CuView.policy_facts`), but nothing in the gate reads it (guardrail).
6. **Deletes:** a `files` trash of at most 10 items in all (stat facts name every item; folders' nested contents
   counted; an uncounted folder or malformed facts fail closed) is the new `trash_few` row (allow, undo kept,
   "Moved 3 items to the Trash"); more stays the delete row's ask. Never a permanent delete.
7. **No "is it done?" turn after deterministic steps** (`hc.cu.settled`): open_url, launch, media, window,
   Spaces, file changes, a structural search Return and the typing / no-Return chord before it. A batch of only
   those, all done, with the model's own sentence, no queued follow-up and no user question
   (`asked.question`) ends the task: no settle screenshot, no extra model call (`cu_end.done_auto`). The prompt's
   `task_done` line names every such route.
8. **Generality lint** (`tests/guardrails/test_generality.py`): string constants (not docstrings), scanned TOML
   values and two-int point literals in brain/hc/cu, brain/hc/safety and the step-outcome verifier may not hold
   app names, bundle ids, URLs, domains or fixed points, outside the policy files (hard_deny.toml, risk.toml,
   launch.toml, policy.toml) and brain/hc/cu/hints.toml; each remaining exception is listed with a reason. The
   prompt's example URLs moved to hints.toml (`HC_HINTS=0` turns hints off).

## Remaining app-specific items (audit, with recommendation)

| Item | Where | Recommendation |
|---|---|---|
| System-prompt process bundles | safety/grant.py | keep (protected) |
| High-risk app and password-manager floors | safety/risk_rules.py, rules/risk.toml | keep (protected); in code on purpose so a rules edit can't drop them |
| Never-names (System Settings, Keychain, ...) | safety/launch_rules.py, rules/launch.toml | keep (protected) |
| Launchers (Raycast, Alfred, Spotlight, Xcode) | safety/search_return.py LAUNCHERS | keep as protected; move to the policy data file |
| Chrome address-bar pin | safety/omnibox_pins.py | replace with a general address-bar rule after the browser trial |
| Editors for a typed line break (TextEdit, Notes, Pages, Mail) | rules/confirm.toml [line_breaks] | replace with a general rule (native document text area in a normal window) |
| Developer-tools pins | rules/confirm.toml [[line_breaks.devtools]] | replace with the browser trial's route |
| Browser list | core/data/browsers.json (used by cu/calls, cu_body, search_return, confirm_rules, session ui_language) | keep as hints-like data; the "native field in a browser" rule should become structural |
| Mail / productivity apps for the reversible-change note | rules/risk.toml [reversible_change] | replace with a general rule (it only adds a note) |
| Well-known app catalog | rules/launch.toml [well_known] | move to hints (it only speeds resolving) |
| Files step's wire app (Finder) | safety/cu_body.py FINDER | keep (the system file manager the client stands for) |
| Wallet and CAPTCHA words (apple pay, recaptcha, ...) | safety/policy_facts.py | keep (words only tighten) |
| Demo apps | cli/demo/apps.py | out of scope (demo) |

## Consequences

- Most sends the user asks for run with no click; injected page text can't unlock one (it never reaches
  `asked`); a confused model can still send to the wrong person in an asked task (Phase B: recipient check).
- The asked words are a small verb list in seven languages: other languages and phrasings fall back to the card
  (fail closed). The human prefers structure and models over word lists; a decisions-model reading of the task
  text is the Phase B alternative.
- Measured with `cu_end.done_auto` / `done_early` / `settle_ms`; the live numbers come with the next live run.

## Re-check 2026-12-24 (coordinator)
- An asked send goes without a card only when a fresh look after the countdown shows it lands where the user
  said: a named person appears as whole tokens (addresses stay one token) in the front window's title, the
  focused or pressed element, or a labelled control; or, for "reply / here", the front window is still the one
  open when the task started. Unverifiable → the card (hc.cu.recipient.verified, send_hold._same).
- Carried tasks: model summaries are removed before any cut; the model read gets only the new words; previous
  words still count for holds.
- Hold words: cancel / stop / abort / scratch / forget / review / approve (+ es/fr/de/it/pt/nl) and phrases
  ("ask me first", "let me review", "wait for my"); a follow-up made only of hold words holds. Everyday words
  ("check", "first", "let me know") are not holds.
- The budget is spent on any posted asked send, not only a confirmed one.
- Residual: in web apps whose window title doesn't name the conversation, auto-send falls back to the card
  until the browser route (general-agent.md § 4) can read the conversation.
