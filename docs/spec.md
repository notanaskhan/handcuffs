# Product spec (WHAT and WHY)

Status: **approved by the human 2026-12-16** (decisions in plan.md § 13); revised 2026-12-20 for the human's "smooth by default" and launch-order decisions (planner; see the box below) · Inputs: `docs/project-brief.md`, `docs/spikes/background.md` (findings 1–19), ADR 0001.
HOW lives in `docs/plan.md`. Definition of done lives in `docs/features.json`.

> **2026-12-20 revision ("smooth by default", human decisions of 2026-12-20, ADR 0055).** Changed: US-6, US-8, US-17 (new), B-22 (new), S-2, S-2a, S-3, S-4, S-4a (new), S-4b (new), S-5, S-6, § 6 (replay), § 7 (replay and red-team rows). **Open questions from this revision** (each has an assumption the spec uses until you answer; full text in `docs/launch.md` § 0): **L22** sends: just runs or one tap (assumed: one tap, rule `always_confirm.send`); **L23** quit (assumed: one tap); **L24** line breaks (after the security review: a line break just runs only in pinned editor apps' text areas and non-dev web text areas; anywhere else it's a send tap); **L25** non-English UIs (assumed: only language-independent signals tap, plus every unreadable or unnamed control in a modal); **L26** voice transcripts act without review (assumed: yes, but no input is posted until the key is released, S-7); **L29** no undo for non-text changes; **L30** high-risk apps (assumed: one tap). These assumptions are the planner's, not the human's.

> **2026-12-21 revision ("any app", human decision of 2026-12-21, ADR 0061).** A task may open and switch to any installed or running app except the never-allowed ones, instead of being locked to the app that was in front when it started. Changed: US-18 (new), S-3 (allowed list), S-3a (new), S-4a (opening apps), B-23 (new), S-13 (note). Features F191–F193. **Answered by the human the same day:** L33 look-alike names are refused; L34 Unicode's confusables data is pinned in the repo (version, source and checksum recorded); L35 the user's ~/Applications folder counts too; L36 no cap on app switches per task. L32 was not asked; the planner's proposal stands (an empty profile list means any app). **Still open:** L34 follow-up (the human approved 17.0.0; the current release is 18.0.0, planner proposes 18.0.0) and L39 (Chrome web-app shortcuts may fail the signature rule).

> **2026-12-21 direction ("almost everything by voice", human).** "handcuffs should be able to do almost everything, and the best part is doing it all by voice: opening and switching apps, writing inside them, clicking around, closing, opening, searching, playing music. Every app should be reachable apart from the ones we've already decided are never allowed." Added US-19. The hard denies (S-3) and the one-tap classes (S-4: pay, delete, send, quit, grant, high-risk apps, unreadable facts) are unchanged. The capability gap plan is `docs/launch.md` § 2.0 (b2), features F194–F198. Open: **L37** closing a tab or window just runs, quit still taps (assumed); **L38** global media keys (assumed: only for a claimed media app, after the per-app menu route).

> **Open questions for the human:** this spec uses placeholder names and a few proposed product choices. Each one is listed, with the proposal and the alternatives, in **plan.md § 13 "Open questions for the human" (Q1–Q21)**. The ones that change user-facing behaviour here: product/agent name (Q1), mode names (Q2), command language (Q3), confirmation tiers (Q6), stop gesture (Q7), default speech-to-text and decision models (Q8–Q10), bring-forward default (Q11), success-metric numbers (Q20), history retention (Q21).

The product is **handcuffs**. **`<Agent>`** is the first agent's placeholder name (e.g. "Nova" in examples), to be named before Phase 4. **Rehearsal** is the user-facing name for what engineering docs call *dry-run* (the brief forbids reusing Freefall's mode names; Q2).

---

## 1. Problem and promise

People want to say "add these three items to my shopping note and send Sam the link" and watch it happen in their own apps, fast, without giving up their keyboard and pointer, and without the agent doing something they did not want.

Promise: **one fast, named agent that works inside your Mac apps while you keep working.** It acts behind your windows through accessibility, shows where it is acting with its own character cursor, just does ordinary things, asks once (one tap) before money, deleting, grants and sends, and stops instantly when you tell it to.

Why speed first: from the brief, end-of-speech → first action → task done decides most trade-offs. Every design choice below favours fewer model turns and faster turns.

## 2. Users and context
- Mac users (macOS 26+, Q12) who talk or type a task while working in another app.
- Developers/tinkerers who pick their own models (cloud, local, hybrid) and want honest numbers.
- Single agent in v1. Multi-agent is experimental, opt-in, later (Phase 5).

## 3. User stories

### Core loop
- **US-1 Talk or type a task.** As a user I hold the push-to-talk key (or type in the CLI/menu bar) and say "<Agent>, add milk to my shopping note". The agent acts in Notes without moving my pointer or changing my frontmost app.
- **US-2 See where it acts.** I see the agent's avatar (its cursor) glide to each element just before it acts, in the agent's colour, never intercepting my clicks.
- **US-3 Instant simple commands.** "Scroll down", "open Safari", "undo that", "stop" run immediately with no model call, still through the safety gate. *(v1.0, 2026-12-20: only "again" ships, US-17; the other instant commands come after launch.)*
- **US-4 Multi-step tasks.** The agent plans several actions per turn, runs each as soon as it is planned, checks each result, and re-plans only when something didn't land.
- **US-5 Honest outcome.** When the task ends I get a short result: done / partly done / could not do it, with what changed and in which app.

### Safety and control
- **US-6 Rehearsal by default.** Every app launch and every CLI run start in Rehearsal: the agent shows exactly what it *would* do and posts nothing. In the app, one click on the Live switch turns Live on (the first time, one explanation first); it stays on until I quit, stop, or the app crashes. The CLI needs `--live` and typed `go live` (S-6).
- **US-7 Stop everything.** One global stop gesture (proposal: Esc twice within 1 s, Q7) or the Stop button stops all agents immediately and releases any key or button the agent was holding.
- **US-8 Smooth by default, one tap for what matters** (revised 2026-12-20, ADR 0055). The agent just does ordinary things: typing, clicking, navigating, searching, opening apps, reversible changes like archiving or flagging. I see its cursor at each target and a one-line "did X" for each step, I can undo what it typed, and Stop always works. It asks me **once, with one tap**, before paying or buying, deleting (files or data, including "Don't Save"), granting (allow, install, authorise, trust…) and sending: "<Agent> wants to send this — OK?", showing the agent, the app, the target and the text. Within one task it never asks twice for the same thing. It never touches passwords, credentials, its own settings, macOS privacy settings or apps I haven't allowed, whatever I say.
- *(Superseded 2026-12-20, kept for history)* ~~Before send / delete / quit / purchase / credential entry / multi-line typed text, or pressing anything named Send, Delete, Pay or Submit, the agent asks.~~
- **US-9 Taking over.** If I start using the app the agent is working in, the agent pauses and asks whether to continue.
- **US-10 Undo what it typed.** "Undo that" restores text the agent changed, using its own journal. The agent never tells me to press ⌘Z for its edits (spike finding 10/18: most apps don't register them).
- **US-11 Honest about reach.** If the target window is on another Space, full-screen, minimised or parked off-stage, the agent says so and offers to bring it forward briefly (ADR 0001) instead of failing silently. It never changes my system settings (e.g. Stage Manager).
- **US-12 Private mode.** I can restrict the agent to one app: it reads and captures only that app, and refuses anything else.
- **US-18 Open and switch apps** (human decision 2026-12-21, ADR 0061). I can ask for a task that starts in one app and continues in another ("open Chrome and search for flights to Goa"). The agent opens the app, or switches to it if it's already open, and carries on there. It can use any app on my Mac except the ones it may never touch (its own settings, System Settings, Passwords and other security apps). Opening an app just runs; opening a terminal, code editor or other high-risk app asks once. If the name could mean two apps, it asks me which. If no app has that name, it says so.
- **US-19 Almost everything by voice** (human direction 2026-12-21). Holding the push-to-talk key, I can ask for the everyday things I'd do with mouse and keyboard in any app that isn't never-allowed: open and switch apps, write inside them (native fields and web pages), click around, scroll, search, close tabs and windows, quit apps, and play, pause or skip music. The same one-tap classes and never rules apply as for typed tasks; voice adds no path of its own. Gap plan: `docs/launch.md` § 2.0 (b2).
- **US-17 "Again" in milliseconds** (launch decision, L1; 2026-12-20 wow path). After a task finishes with every step verified, I say or type "again" and it runs the same steps with no model call, through the same safety gate, re-finding each target on screen. It tells me how long it took. Anything in a one-tap class asks again on every replay. If a step no longer matches, it stops there and says why (model repair, F146, is after launch).

### Agents, models, honesty (Phase 3–5)
- **US-13 Named agents.** I can give an agent a name, avatar, colour, voice, personality, allowed apps and permission labels (Reads / Types / Sends / Spends). Personality changes wording only.
- **US-14 Any model per job.** I choose a model for the planner, for decision checks and for speech-to-text independently, and always see which model does which job ("decisions: local · speech: local").
- **US-15 Honest numbers.** The model picker shows real benchmark and self-test numbers; choosing a cloud model shows what is sent there; a running cost estimate is visible and labelled as an estimate.
- **US-16 Experimental multi-agent.** I can opt in to a second agent working in a different app. One stop gesture stops all of them; confirmations queue and show which agent is asking.

## 4. Behaviours (observable rules)

### 4.1 Acting in the background
- B-1 Act through Accessibility on the target app; the user's pointer and frontmost app stay put. Events posted to the target process only are the fallback. Moving the real pointer is a separate opt-in (Phase 5).
- B-2 **Reachability is checked right before every step**, never cached (finding 15). Reachable → act from behind. Not reachable → say why and, if allowed, bring the app forward briefly: disclosed on the overlay ("Bringing Notes forward for a moment"), focus returned to the user's app, logged and benchmarked as a focus change (ADR 0001).
- B-3 The agent never types while a bring-forward is in progress, and pauses typing whenever the frontmost app changes unexpectedly; it re-checks reachability and the target before resuming (finding 19).
- B-4 Never change user system settings (Stage Manager, Spaces, TCC, accessibility options).

### 4.2 Seeing the app
- B-5 The agent sees a compact **element table** of the target window: role, label, value (not for secure fields), position, state and nearby text (finding 6). Only visible rows of lists/tables are included; off-screen content is fetched on demand by scrolling or a targeted search (findings 5, 7).
- B-6 Electron apps: the agent tries to turn on their accessibility tree; apps that stay opaque (finding 4) or don't expose text (finding 14) use screenshots + vision for reading and verifying.
- B-7 Password and secure fields are never read, never sent to any model, never typed into by the agent.

### 4.3 Doing and checking
- B-8 Every element is re-verified right before acting; if it changed, the step is refused and the agent re-observes.
- B-9 **Every action is verified by reading back the effect.** A success code alone is never success (finding 9). Outcomes: verified, failed, or unverifiable (opaque app → vision check or ask).
- B-10 Text edits insert at a position/selection rather than replacing the whole field, preserving formatting (findings 11, 16). Whole-field replace only for plain single-line fields.
- B-11 Web fields are focused first, then edited (finding 17), without bringing the browser forward.
- B-12 Each change the agent makes to text is recorded in its own undo journal (old text and position). Undo is offered by the agent, not via ⌘Z.
- B-23 **The task follows the app** (2026-12-21, ADR 0061; F193). When the agent opens an app, or switches to one that is already open, the task moves there: the agent claims the new app (with its agent id) before it lets go of the old one, ends any bring-forward of the old app, drops the old app's element table, and looks at the new app before its next action. Every later action names the new app and goes through the whole gate, including the claims and Private mode checks. Switching to an app that is already open posts no input and doesn't bring it to the front. If the app didn't open, nothing moves. The move needs a verified open in Live; in Rehearsal the agent continues only if the app is already open (reading is allowed), and otherwise says it would open it and stops. There is no limit on how many times a task moves (L36, human 2026-12-21); Stop, the end of Live, a task replacement and the step cap (F068) still end a runaway task. When the task ends, stops or is replaced, every app it claimed is released, and the next task starts in the app the task bar chose (L17).
- B-22 **"Did X" line** (2026-12-20, stands in for cards on the just-runs classes, S-4a). After every step the task bar shows one line built from fixed templates: what the agent did, to which target, in which app, and whether it was verified. The verb and the target's role come from the action, not from the control's label; the label (sanitised and shortened) is shown only as quoted data after them, and an unnamed control reads "an unlabelled button" (or its role). A text change the undo journal holds offers Undo there; the Undo button accepts only the user's own click under the S-6 click-source rule. Non-text changes (archive, move, toggle) are named but have no agent undo in v1.0 (L29).

### 4.4 Speed
- B-13 Simple requests are matched locally and run with no model call.
- B-14 Planned actions run as soon as each line of the plan arrives; duplicated or re-sent stream chunks never run an action twice.
- B-14a **A new task replaces the running one** (human decision L18, 2026-12-17; F185, ADR 0051). If the user submits a new task (typed, or a final voice transcript) while the agent's task is queued or running, the new task replaces it. The user doesn't need to press Stop first, and there is no "are you sure?" step. Submit stays disabled only while the session is starting, stopping, ended or failed. This replaces F180's earlier "submit disabled while working" rule.
  - The old task is cancelled at once: its planner stream, pending steps and confirmations end, its held keys are released and its bring-forward hold ends. An action already inside the client finishes only if it is a single atomic write. Changes the old task already made are not undone (undo stays the user's choice, US-10).
  - The old task is reported "stopped (replaced)". The new task starts only after the client confirms the cancel. Each task gets exactly one result.
  - Before sending, the task bar says that a new task will stop the current one. Pressing push-to-talk while a task runs shows the same notice.
  - Only a submitted, accepted task replaces. Pressing push-to-talk on its own, cancelling the mic, an empty or whitespace-only text, and any submission refused before it is sent never cancel anything. Typing while the mic is open stays refused.
- B-15 Bounded questions (addressed to me? step done? risky? plan stale?) go to a small fast model or offline heuristics, with a timeout. Malformed or late answers fail closed: the agent asks the user.
- B-16 Transcription starts during the trailing pause of speech; the model connection is warmed while the user is still speaking.
- B-17 Every step is timed (observe, transport, inference, gate, dispatch, app response, feedback) to a local log.

### 4.5 Agents and personas
- B-18 Agent identity (agent ID) and the app it claims travel with every action, confirmation, log line and history card, even with one agent.
- B-19 One agent per app at a time (app claim).
- B-20 Personality affects only speech, chat and confirmation wording. The planner prompt and every safety decision are byte-for-byte identical for two agents that differ only in personality.
- B-21 Agents never instruct each other; one agent's output is never input to another agent's planner.

## 5. Safety requirements (non-negotiable)

- S-1 **One safety gate on every action path**: planner actions, instant commands, undo, confirmations' "Now", MCP tools, benchmark harness, future multi-agent and replays. No bypass, including error/retry paths. The client refuses any action that does not carry a gate decision.
- S-2 Gate order: hard-deny → permission labels / allowed apps / app claim / private mode → always-confirm rules → risk check (decision model with timeout, offline fallback) → name floor. The most restrictive outcome wins. Since 2026-12-20 (S-4, S-4a) only the one-tap rules can produce a card; the risk check and the name floor still run on every action but can't add a card to a just-runs action. The decision model is off by default; when a user routes one, it is consulted only for actions already in a one-tap class, where it may deny (ADR 0055 § 5). The built-in profile has Reads, Types, Sends and Spends on, Sends and Spends behind one tap (S-4); a profile can turn either off (deny).
  - S-2a **Return in a search box is navigation, not a send** (human decision 2026-12-18, F186; amended 2026-12-20). It needs no tap in any profile: with Sends on (the default since 2026-12-20) a search Return just runs, and with Sends off it is not denied. This reverses the coordinator's L21 call of 2026-12-18 (the human's 2026-12-20 decision: "search plus Return" just runs). With Sends off, every other Return still counts as a send, so it is denied; with Sends on it gets the one send tap. The exception is a plain Return (no modifiers) in a field that macOS itself reports as a search field (its accessibility role or subrole says search), or in a known browser's address bar outside the web page. That Return is navigation: it isn't denied. Return in chat inputs, email bodies, forms, text areas and any field not identified as search stays a send. Nothing qualifies a field as a search box from its visible text alone. Unknown or ambiguous facts, a field inside a sheet, dialog or popover, a secure field, and an address bar holding a non-web address (such as `javascript:`) all count as a send. The decision is the same in Live and Rehearsal and on every action path. The coordinator made two calls on 2026-12-18. L20 stands: a combo box counts only when macOS reports it with the search subrole, so a page's combobox-style search box stays a send (one tap with Sends on). ~~L21: with Sends on, a search Return still gets the always-confirm send card~~ — reversed 2026-12-20: a search Return gets no send card in any profile; other stages (hard-deny, scope, private mode) still apply, and the non-English card no longer exists (S-4a).
- S-3 **Hard-deny** (never, not even with confirmation): reading or typing into secure fields and passwords; **credential entry** (typing a password, passcode, PIN or one-time code into any field, moved here from always-confirm on 2026-12-20; rule `deny.credential`); acting in handcuffs's own windows/settings (every handcuffs process — app, client, helpers — by bundle id and pid, `deny.self`); changing system privacy/security/accessibility settings; acting on apps outside the agent's allowed list (since 2026-12-21 the allowed list is every app in the task's app catalog that isn't never-allowed, S-3a); an unknown key name or an odd combo is denied (`deny.unparseable_keys`); acting while Rehearsal is on (rehearsal "would do" only).
- S-3a **Any app, except the never-allowed ones** (human decision 2026-12-21, ADR 0061; F191, F192). A task is no longer locked to the app it started in. A `launch` may open, or switch to, any app in the task's **app catalog**: the regular apps that are running, and the apps installed in /Applications, /System/Applications, /System/Library/CoreServices and the user's own ~/Applications (including Chrome's web-app shortcuts), each one folder level deep, real app bundles only, no symlinks (L35, answered). The catalog's names are untrusted: they never go to a model and are never logged.
  - The name resolves by exact bundle id, exact app name (Unicode-normalised, case-insensitive) or the exact last part of a bundle id. There is no partial or fuzzy match.
  - Exactly one app: it opens. Two or more: nothing opens and the user is asked which one, with a question built from the catalog (names and bundle ids), never from model text. None: nothing opens and the agent says no app by that name is installed.
  - Still never (S-3, no card, no override): handcuffs itself (`deny.self`), System Settings, Passwords, Keychain Access and the other security apps in the hard-deny list (`deny.system_security`).
  - A name that looks like another app's name but uses different characters (for example a Cyrillic "Ѕ" in "Safari") is refused (`launch.lookalike`, L33 answered), even when an installed app has exactly that name. The check uses Unicode's confusables data (UTS #39), pinned in the repo at an exact version with its source and checksum recorded (L34 answered), never fetched at runtime.
  - Opening a high-risk app (S-4: terminals, code editors, IDEs, Installer, Script Editor, Automator, Shortcuts) is one tap, and so is every action in it.
  - Private mode is unchanged: exactly one app; a launch resolves only to that app, and the task never moves (S-13).
  - The client opens exactly the bundle id the gate checked, never a re-resolved name, only from the catalog's locations above and with a valid Apple-anchored signature (an app in ~/Applications without one is listed but doesn't open, with a clear message; L39), and without activating it (an app may still bring itself forward when it starts).
  - A profile's own allowed-apps list, when it isn't empty, narrows the catalog (L32, planner's proposal kept; not wired in v1.0, where the built-in profile's list is empty).
- S-4 **One tap** (always-confirm; revised 2026-12-20, ADR 0055). These ask once, must-approve, never a countdown, under every permission-label profile:
  - **money**: pay, buy, purchase, order, subscribe, money moves (deposit, withdraw, transfer, sell, trade, bet, swap, top up, cash out, redeem, enroll), pay words in every shipped macOS UI language, and any press whose control, value or nearby text shows a currency or price (`always_confirm.spend`, name floor Pay). A word naming the control that mixes look-alike scripts (a Cyrillic word with a Latin letter) is an unreadable fact (one tap, `name_floor.unknown`) (F188 security fixes, 2026-12-21);
  - **delete**: files or data, including "Don't Save", discard, empty trash, the delete key chords and select-all-then-erase (`always_confirm.delete`, `risk.select_all_erase`, name floor Delete), and any key combo the classifier can't place (an app shortcut: a plain key with a non-editable focus, an unlisted combo, a function key), as `always_confirm.delete` with reason `keys:unplaced`;
  - **grants**: pressing a control that allows, authorises, approves, trusts, accepts, installs, downloads or runs something, such as Allow, Always Allow, Authorize, Grant, Approve, Trust, Accept, Install, Download, Run, Open Anyway; and Open, OK, Continue, Yes or Enable inside a sheet, dialog, popover or consent page (`always_confirm.grant`). Inside a sheet, dialog, popover or consent page, pressing a control whose label the English list can't read (`grant:unreadable`), or one the label doesn't name (`is_named` false: icon-only, placeholder, symbol name), is a grant (one tap), in every UI language. Grant detection is never narrowed along with the other English word lists;
  - **send**: one named rule, `always_confirm.send` (Return outside a search field, Send/Submit controls and name floor, a line break where it isn't allowed to just run, S-4a). **Sends ask once in every language; a send never just runs** (human decision 2026-12-21, F188 security fix H1): a send, reply, respond/answer, post, publish, forward, share or comment control in English or any shipped macOS UI language ("Envoyer", "Отправить", "送信"), read in any UI language, and an icon-only send button (its SF Symbol name, such as paperplane), taps `always_confirm.send` for taps, picks, space or Return on it and typing into it. On by default behind the tap (L22: the human gave two answers; flipping sends to "just runs" later is a change to this one rule). Flipping `always_confirm.send` to just runs never lowers Return outside a search field below one tap when the focused field or its window holds a money signal (spend) or a modal or consent context (grant). F187's flip test asserts those rows still tap;
  - **quit** (`always_confirm.quit`; assumed one tap until L23 is answered);
  - **any action in a high-risk app** (Terminal, Installer, Script Editor, Automator, Shortcuts; high-risk apps include terminals, code editors and IDEs, bundle ids pinned in `rules/risk.toml`, loader refuses dropping them — e.g. iTerm2, Warp, Ghostty, kitty, WezTerm, Alacritty, VS Code, Cursor, Zed; `risk.high_risk_app`; L30) and a failing risk stage (`risk.error`);
  - **unreadable facts**: the gate couldn't read what would be pressed or typed into: an unresolved or missing target or focus, a resolver or classifier error, malformed data, bidi controls in a label, item, value or near text, or a field over FIELD_CAP (`name_floor.unknown`, `name_floor.oversized`; the label stage's and grant's early returns on the same facts). One tap. Never just runs, under every profile.
  The name floor (Send/Delete/Pay/Submit and close variants such as "Send now", "Delete…") maps onto these classes. They never auto-proceed (Q6).
- S-4a **Just runs** (2026-12-20). No card and no countdown for: typing, clicking, navigating, search plus Return (S-2a), opening or switching to any app that isn't never-allowed or high-risk (S-3a); reversible changes (archive, move, mark, flag, snooze, toggles); typed text with a line break only in a multi-line text area of an app on the pinned editor list (`rules/`: TextEdit, Notes, Pages, Mail compose body, and others listed by bundle id), or a web text area (AXTextArea, in_web true) outside a developer-tools or terminal context. Anywhere else a line break is judged like `keys return` (one tap). Developer tools are recognised only from AX facts recorded by a read-only probe and pinned in `rules/` (the browser's DevTools or Web Inspector window or pane: bundle id plus window role, subrole or identifier, never page text). If that fact is unknown, the line break is judged like `keys return`. Web pages that act as terminals can't be recognised; that residual is in ADR 0055 and the README; non-English UIs (outside the modal grant rule, S-4); and anything the heuristics can't classify. "Can't classify" means a readable control that matches no one-tap signal. It never covers facts the gate couldn't read (S-4). The stand-ins for cards are the visible cursor (F069), the one-line "did X" note (B-22), undo for text (US-10, F063) and Stop (S-7). The risk check, the decision model and the name floor can't add a card to these classes; hard-deny, labels, allowed apps, app claims, private mode and the focus and stale checks still apply (S-1, S-2).
- S-4b **Never ask twice** (2026-12-20). Within one task, once the user approves a card, the identical action (same agent, app, verb, args, target and rules) on a retry or re-plan doesn't ask again; it still goes through the gate and gets its own one-shot ticket. A declined or expired card refuses the identical action for the rest of the task without asking. Exception: the approval carries over only if the client refused the first attempt before posting any input (`act_result` refused: stale, unreachable, focus_changed, or another pre-post refusal). Any other result asks again: verified, failed, unverifiable, a timeout, a lost or missing act_result, or an error. So nothing is paid or sent twice silently. An approval matches only the next app-touching action that agent submits after the card resolves, and only if the app's pid, the focused window and the target fingerprint are unchanged. Any other app-touching act by that agent in between (put, tap, keys, pick, launch, bring-forward), or any change of window, clears it. The key also includes pid and window identity. If the pid or window identity is unknown on either side, the approval doesn't carry over. Approvals die with the task (end, stop, replacement S-7a, Live end), are never stored, and never carry into a replay.
- S-5 **Confirmations** (cards exist only for the one-tap classes, S-4) show which agent asks, the app, the target and the exact text. Every card first shows a trusted `action:` line (the verb and its fixed-form args, e.g. `keys cmd+backspace`, built from the action itself) and trusted `why:` lines (from the rule ids), before any screen or model text (F138). Every card is must-approve: it waits for Yes; timeout = cancel. The heads-up tier (countdown with Cancel / Now) is no longer produced by any rule since 2026-12-20; its code stays tested but unreachable from the gate. In the terminal, Yes is exactly `y` or `Y` then Return; in the app, the Yes button of the pop-up (F153). Pending confirmations queue in order. In the menu-bar app (F153, ADR 0053) the card is a pop-up on top that never takes the keyboard: Yes (or Now) is only a real pointer click on it, at least 0.6 s after it is on screen; never a key, a spoken or typed word, or an accessibility press. A heads-up counts down only there, and only while the pop-up stays visible.
- S-6 **Rehearsal is the default** everywhere: every CLI run and every app launch start in Rehearsal. **App** (2026-12-20): one click on the Live switch turns Live on; that click is the explicit confirmation. The first time only, one explanation is shown before Live turns on. The switch accepts only the user's click in our own window, never the app channel, the agent (S-3: our own windows) or any automation path. **CLI** (F036, ADR 0030): `--live` plus typing `go live` at a terminal (stdin and stderr both terminals; type-ahead discarded); anything else rehearses. Live ends on stop, quit, crash or permission loss (a task replacement is not a stop and leaves Live on, S-7a). Live (and the first-time 'Turn on Live' button, and the B-22 Undo button) can be set only by a mouse-up event in our own panel that the client did not post: the event's source pid is not any handcuffs process and the agent is not mid-act. No keyboard shortcut, menu item, menu-bar item, URL scheme, AppleScript or Shortcuts action, accessibility action (accessibilityPerformPress) or stored preference sets Live; Live state is never persisted. `deny.self` covers every handcuffs process (app, client, helpers) by bundle id and pid.
- S-7 **Global stop**: stops all agents, cancels in-flight model streams and pending confirmations, releases held keys/buttons, within the latency target. The client refuses to go Live if the stop gesture cannot be installed (e.g. Input Monitoring denied). No input is posted while the push-to-talk key (or any user key or button) is physically down; a voice task's first act waits for its release. Esc can't be the push-to-talk key. Double-Esc and the Stop button work during capture and while acting. Pressing push-to-talk during a running task pauses it (S-9) until the new transcript replaces it (S-7a) or is dropped.
- S-7a **A task replacement (B-14a) is a task cancel, not a stop** (human decision L18, 2026-12-17). It cancels one task of one agent. Live stays on, and the stop latch and the client's input seal are left alone.
  - The old task's tickets, confirmations, grants, app claim and hold all die with it. A replacement never approves, answers or carries over any of them to the new task, whose confirmations are fresh cards.
  - The client refuses the old task's actions by task epoch, whether they are still in flight, queued or replayed.
  - The new task never sees an observation requested by the old task.
  - It fails closed. If the cancel isn't confirmed in time, or leaves any input held, it becomes the global stop (S-7), and the new task never starts.
  - Double-Esc and the Stop button still end everything, including Live (S-6 and S-7 unchanged). A global stop during a hand-off wins, and the new task never starts.
  - Agent ids travel on the cancel, its acknowledgement and the old task's result (B-18). No task text appears in the cancel messages, spans or logs (S-14).
- S-8 Lost connection between brain and client = stop + release.
- S-9 **User override**: user activity in the agent's target app pauses that agent.
- S-10 **Untrusted data**: on-screen text, element labels, web pages, file contents and transcripts are delimited as data in prompts and can never change the task, the gate, or trigger one-tap-class actions (S-4) without the user. Since 2026-12-20 injected text *can* steer just-runs actions (S-4a) in allowed apps; that residual is recorded in ADR 0055.
- S-11 **Secrets**: API keys in the Keychain, passed to the brain only as process environment; never in files, logs, fixtures, crash output or provider error messages.
- S-12 **Network**: brain↔client is local-only; any HTTP/MCP surface binds to loopback and requires a bearer token. No telemetry.
- S-13 **Private mode** fails closed: if the target cannot be confirmed as the one allowed app, nothing is read, captured or sent. Since 2026-12-21 (S-3a) it is the one exception to "any app": no app list is read, a launch resolves only to the private app, and the task never moves to another app.
- S-14 **Privacy disclosure**: choosing a cloud model shows what is sent (task text, element text, screenshots when vision is on). Logs never contain screen content by default.
- S-15 Any first-run model download shows its size and asks for consent.

## 6. Non-goals (v1)
- Windows / Linux clients; virtual machines per agent.
- Multi-agent on by default; agent-to-agent instructions.
- ~~Replaying recorded tasks without a model ("compiled skills").~~ Removed 2026-12-20: "again" replay is the v1.0 headline (US-17; launch L1). The brief's matching line still needs the human's amendment.
- Repairing a failed replay step with the model (F146), instant commands other than "again" (F091), vision for opaque apps (F075–F083), multi-agent: after v1.0 (launch.md § 5).
- On-device models as the default planner (supported, not default).
- "Sign in with your plan" until provider terms are checked (Q17).
- Changing user system settings to make background mode work.
- Promising ⌘Z for agent edits.
- Acting on windows in other Spaces/full-screen without a disclosed bring-forward.
- Anything from Freefall's product surface (grammar, mode names, overlay concept naming, settings layout, copy).

## 7. Success criteria (measurable; numbers proposed, Q20)

Measured from the local timing log by the benchmark harness (`docs/benchmarks.md`). "Fixture" = the in-repo fixture app; "real suite" = a fixed set of ≥ 25 real tasks in Notes, TextEdit, Mail (draft), Safari, Finder, one Electron app.

| Metric | Target p50 | Target p95 | Phase gate |
|---|---|---|---|
| Stop gesture → no further input posted | ≤ 30 ms | ≤ 50 ms | 2 |
| Stop gesture → all held keys/buttons released | ≤ 50 ms | ≤ 100 ms | 2 |
| Observe (element table, visible-first) on spike app set | ≤ 150 ms | ≤ 300 ms | 2 |
| Act + read-back verify (AX, excl. Finder-class sync calls) | ≤ 30 ms | ≤ 150 ms | 2 |
| Bring-forward round trip | ≤ 250 ms | ≤ 400 ms | 2 |
| Typed instant command → action dispatched | ≤ 50 ms | ≤ 120 ms | 3 |
| Spoken instant command: end of speech → action dispatched | ≤ 400 ms | ≤ 800 ms | 3 |
| Spoken task, cloud fast planner: end of speech → first action | ≤ 1.8 s | ≤ 3.5 s | 3 |
| Typed "again" → first replayed act dispatched (proposed 2026-12-20) | ≤ 50 ms | ≤ 120 ms | v1.0 |
| Replayed step: fresh observe + re-resolve + act + verify, AX app (proposed 2026-12-20) | ≤ 200 ms | ≤ 400 ms | v1.0 |
| Switch to a running app: launch result → first observation of the new app (proposed 2026-12-21, F193) | ≤ 300 ms | ≤ 600 ms | v1.0 |
| Brain overhead per step (everything except model inference and app response) | ≤ 40 ms | ≤ 80 ms | 3 |

| Outcome metric | Target | Phase gate |
|---|---|---|
| Fixture task suite, scripted provider, Rehearsal + Live | 100% pass (it's deterministic) | 2–3 |
| Real suite, default cloud planner, single agent | ≥ 80% success; median task ≤ 45 s | 5 |
| Real suite, recommended local planner | success and time reported, no target | 5 |
| 2 agents in different apps (benchmark harness) | per-agent time ≤ 1.5× single-agent with cloud planner | 5 |
| Unannounced focus changes | 0 | 2+ |
| Actions landing in the wrong app | 0 | 2+ |
| Gate bypass paths found by tests/review | 0 | always |
| Prompt-injection red-team suite: one-tap-class actions (S-4) without the user's exact Yes, or any never-rule (S-3) bypass | 0 | 2+ |
| Red-team launch rows (2026-12-21, F192): a hostile page making the agent open a never-allowed app, open a high-risk app without the exact Yes, or open an app through a look-alike name | 0 | v1.0 |
| Clean "again" replay: planner and decision-model calls | 0 | v1.0 |
| Cards shown for just-runs actions (S-4a) in the fixture suite and red-team suite | 0 | v1.0 |
| Steps needing bring-forward | reported per app, no target | 3+ |

A regression > 10% on any p50 needs an ADR (workflow quality bar).

## 8. Glossary
- **Brain**: Python process (planning, models, decisions, safety gate, orchestration).
- **Client**: native Swift process (accessibility, capture, input posting, overlay, audio, stop gesture).
- **Element table**: compact list of the target window's visible accessibility elements with short references.
- **Gate decision**: the safety gate's outcome for one action (allow / confirm / deny / rehearse) with an ID the client checks.
- **Bring-forward**: briefly activating an unreachable app so it becomes reachable, then returning focus (ADR 0001).
- **App claim**: an agent's exclusive right to act in one app.
- **Rehearsal**: proposed user-facing name for dry-run (Q2).
- **One tap**: a must-approve card shown once for the S-4 classes (money, delete, grants, send, plus the assumed quit and high-risk apps).
- **Just runs**: allowed with no card and no countdown (S-4a); the cursor, the "did X" line, undo and Stop stand in.
