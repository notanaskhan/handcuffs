# v1.0 launch plan

Status: **draft by the planner, 2026-12-17**, from the human's launch decisions of the same day. **Revised 2026-12-20** for the human's decisions of that day: wow features first (new order in § 2.0, which supersedes the order of § 2.1–§ 2.7 and the timeline in § 3), public preview with no private beta (§ 1), unsigned DMG, "smooth by default" confirmations (spec S-4/S-4a/S-4b/S-6, ADR 0055, new features **F187–F190**) and lighter contract reviews (§ 6). New open questions **L22–L31** below. Inputs: `docs/project-brief.md`, `docs/spec.md`, `docs/plan.md`, `docs/workflow.md`, `docs/features.json`, `docs/progress.md`, `docs/decisions/`.
Feature ids refer to `docs/features.json`. New launch features are **F136–F178**, plus **F179** (Live pre-act hardening, split from F036 on 2026-12-17) and **F180** (menu-bar task input, from the F101 contract on 2026-12-17), plus **F181–F185** (2026-12-17: F049 contract proposals P1–P3 and the demo's "new task replaces the running one"), plus **F186** (2026-12-18: search boxes aren't sends).

---

## V. Vision-first plan (human 2026-12-23): supersedes § P's order where they conflict

**Goal.** Anything a person can do on a Mac screen, Atlas can do by voice: open apps, search, click, type, scroll,
play/pause/skip media, fill forms, compare options, search and book hotels and flights up to the payment step. Basic
tasks work every time, in any app.

**Architecture (ADR 0073).** Hybrid, vision-first: screenshots + real pointer/keyboard through the Claude API
computer use toolset (as the current docs specify), our extra actions (paste, launch, spotlight, open_url,
space_left/right), AX as context and click-point hit-test (never a gate), old AX-heavy paths behind a flag until the
live suite shows the new path beats them. Provider interface for other computer-use models later.

**Safety.** docs/policy.md is the one allow/ask/deny table; the gate is built from it and matrix-tested.

**Live suite.** Real app in a macOS VM (clean snapshot per run, typed tasks), checkable end states, run records
(steps log, a screenshot per step, actions, time per step, final state). Capability ladder; a level is done at
≥ 9/10 per scenario:
1. Basics: open any app; switch apps; open a URL; new tab; scroll; close a tab; Finder → Downloads; Calendar → today.
2. Search and media: YouTube search → play first → pause → resume → next; Music/Spotify play an artist; Google
   search → open the 2nd result.
3. Text: new note with given text; edit text; copy from a web page into Notes; fill a simple web form, no submit.
4. Multi-step web: compare 3 products' prices; a restaurant's opening hours; download a file to Downloads.
5. Booking flows, stop before paying: cheapest flight Dubai → London for given dates; best-rated hotel under a
   budget; reach checkout and stop.
Fix loop: classify the root cause (perception, grounding, action, planning, gate, timing, environment), fix the
general mechanism, add a class check across ≥ 3 apps/sites, re-run the whole suite. 3× smoke after each merge, 10×
to sign off a level. **Merge only with lint + offline tests green and no live regressions.**

**Budget.** ≤ $25 per full sign-off run, ≤ $100 per week; stop and ask before exceeding; report spend each session.

**Decisions (2026-12-23).** Hands-free background audio: "Atlas, …" required only while a task runs. Listening
auto-off after 3 minutes with no command. Wait for a ~0.5 s typing pause before switching apps. Delete
~/Documents/handcuffs after the check (old branches pushed). Screen ownership: while Atlas works it owns the screen
and pointer and yields instantly to the user. Privacy: screenshots to Anthropic by default with Screen Recording
onboarding, a plain disclosure, and hard exclusions (handcuffs' windows, Private mode, password managers).

**Order of work.** (1) docs + ADR + policy outline; (2) ~/Documents/handcuffs check, then delete; (3) `make
relaunch`; (4) design note (docs/design/vision-first.md) and the live harness (CLI first, then the menu-bar app),
VM setup doc; (5) baseline run on levels 1–2 on the current build; (6) policy table → gate; (7) the vision-first
path, re-run 1–2 and compare; (8) climb the ladder. Max 2 parallel builders.

**Reporting.** Live pass rate per level · Try this now · Changed · Needs me · spend.

---

## P. Product mode, ship now (human 2026-12-22): supersedes §§ 0–2 wherever they conflict

**Goal.** A real, installable, beautiful Mac app in people's hands as fast as possible. **Success test:** a stranger
installs the DMG, gets through onboarding without help, holds ⌃⌥V, says "open Chrome and search YouTube for lo-fi
music", and it finishes on its own while they watch the agent cursor do it; then 4 more everyday tasks work the same way.

**Rules for this sprint**
1. **Feature freeze** on everything not listed below. No new features.json entries. Parked (cleanly, on their
   branches): multi-agent (F122–F135), replay (F140–F150, F157; branch `f140-wip`), benchmarks (F099, F100, F134,
   F135), extra model adapters, extra hardening, mutation testing, F094, F109, F110, F161–F173 except the items below.
2. **Merge on green `make lint` + `make test`.** No evaluator rounds, no mutants. Skipped reviews are logged as review
   debt in progress.md.
3. **One exception:** changes to what the agent may do (safety gate, launch rules, risk classes, Live default,
   confirmation logic) get **one** security-reviewer pass before merge; fix HIGH only. Applies to today's merges too
   (F192, launch-from-high-risk fix, F193, F195, live-default ADR 0063, F068).
4. **Non-negotiable safety (keep working):** double-Esc and menu Stop always stop everything; pay, delete, send, quit,
   grant and high-risk apps (terminals, IDEs, password managers) still ask. The human's note says "sending and spending
   are off by default at launch"; main has them **on behind one tap** since F188 (2026-12-21): open question **P1**.
5. **Build vertically:** every session ends with something the human can try end to end.
6. **2–3 parallel builders at most.**

**The experience, in priority order**
1. **Turn loop (F068)** until done/fail/needs-you, max 30 steps, and these 5 tasks reliable from the menu-bar app:
   Chrome → YouTube lo-fi (play first result) · Notes "buy milk and eggs" · Safari → apple.com · Finder → Downloads ·
   Calendar → today.
2. **Visible experience** (design doc first, `docs/design.md`, 2 directions, human picks): agent name (placeholder
   "Atlas", replaces "cli") + menu-bar character with states (idle, listening, thinking, acting, needs you, done,
   stopped); live caption while holding ⌃⌥V; gliding agent cursor + target highlight; floating step panel; Done +
   Undo; calm confirmation card (action, app, Allow/Cancel, countdown); human-sentence errors. Not Freefall-like, no
   frosted-glass pill, no glowing orb, no purple gradients.
3. **Onboarding** under 3 minutes: welcome → what it can do → Accessibility, Screen Recording, Microphone (plain
   words, deep links, live checks) → model + API key (Keychain) → a practice task that works.
4. **Installable** (F159 + F160): bundled Python, no repo/uv/terminal, `make dmg`; signing/notarization switchable
   for the Developer ID; unsigned DMG with right-click → Open steps until then. Fix the SIGTERM quit bug.

**Today:** public snapshot (squashed, scanned, Apache-2.0, README/CONTRIBUTING/SECURITY; the human publishes it, we
never push it) and a 15–30 s demo script. **This week (alpha):** GitHub release with the DMG, install steps,
Discussions for feedback, opt-in crash reports (no telemetry); README gets the GIF, install link, works-with list.

**Reporting:** each session ends with: Try this now · Demo script · Needs you · Next. No test counts unless asked.

**Answered 2026-12-22:** P1 Sends/Spends on, each asks once; every other ask class removed except the security floor (system permission grants, password managers); design direction Graphite. **Open:** P2 licence: Apache-2.0 now (L3 said MIT; Apache-2.0 wins).

---

## 0. Open questions for the human

None of these block the first wave. Each one has a proposal that the plan assumes until you answer.

**Status after 2026-12-21:** L32–L36 answered (table below); L40 answered 2026-12-21 (Safari's Apple link only). L37–L38 answered 2026-12-21 (L37: closing just runs; L38: music through the music app). Open: the L34 version follow-up (coordinator pinned 18.0.0 per the pin-latest rule), L39. **Status after 2026-12-20:** L1 answered (replay is the headline; spec § 6 amended, the brief still needs your edit). L2 answered for v1.0 (ship the placeholder name, F152). L3 answered (MIT; F171). L7 and L12 obsolete (no private beta). L15 amended (Sends and Spends on, each behind one tap). L21 reversed (a search Return needs no tap in any profile). L19 stands. New: L22–L31.

### New open questions (2026-12-21, "almost everything by voice" and follow-ups)

| # | Question | Proposal (assumed until answered) | Blocks |
|---|---|---|---|
| L34 follow-up | **Confusables version.** You approved pinning UTS #39 **17.0.0**. That number was the planner's stale figure: the current release is **18.0.0** (2026-08-27; data https://www.unicode.org/Public/18.0.0/security/, dated 2026-09-01). | Pin **18.0.0**, the latest release (CLAUDE.md pinning rule), with its SHA-256 in ADR 0061. Say "17.0.0" if you want the older file. | F192 |
| L37 | **Closing a tab or window.** Today cmd+w is classified as quit, so closing a tab asks like quitting an app. | Closing (cmd+w, cmd+shift+w, cmd+alt+w, a window's close button, Close menu items) **just runs**. Quitting (cmd+q, cmd+alt+escape, Quit menu items) keeps its one tap. A save sheet that appears is judged as today ("Don't Save" is a delete tap). The one-tap classes are unchanged; this only says closing isn't quitting. Residual: a page can make the agent close a tab with unsaved form text. | F195 **Answered 2026-12-21: just runs, as proposed (quit still taps; macOS's own Save dialog stops the agent).** |
| L38 | **Global media keys.** Play, pause, next and volume keys are system-wide: they go to whatever app macOS says is playing, not to the agent's claimed app, so they don't fit the per-app claim rule. | Use the per-app menu command first (F196: Music "Controls > Play", Spotify "Playback > Play/Pause"). Allow media keys (F197) only while the claimed app is a pinned media app (Music, Spotify, Podcasts, TV), and only if a documented posting API exists; otherwise drop F197. | F197 **Answered 2026-12-21: no global media keys. Music goes through whichever music app the user has (Apple Music, Spotify or another) via F196's menu command; F197 dropped.** |
| L39 | **Chrome web-app shortcuts and signatures.** Including ~/Applications (L35) lists Chrome's web-app shortcuts. They may be ad-hoc signed, and LaunchTrust only opens Apple-anchored signed apps (App Store, Apple, Developer ID). | Keep the signature rule for every root. ~/Applications is user-writable, so an unsigned app dropped there should not open by name. If the batch shows the shortcuts are ad-hoc signed, they are listed but don't open ("open Chrome and go to youtube.com" still works). Alternative: allow ad-hoc bundles in `~/Applications/Chrome Apps.localized/` whose executable is Chrome's app-shim loader. | F191 manual step |

### Answered 2026-12-21 ("any app", ADR 0061)

| # | Question | Answer |
|---|---|---|
| L32 | **Profile allowed-apps lists.** What does a non-empty profile `allowed_apps` list mean now that tasks may use any app? | Not asked; the planner's proposal stands. An empty list means any app that isn't never-allowed. A non-empty list narrows the catalog to those bundle ids (the start target must be in it). Not wired in v1.0; F123 wires it. |
| L33 | **Look-alike app names**: refuse, or one tap? | **Refuse** (`launch.lookalike`), even when an installed app has exactly that name (human, as proposed). |
| L34 | **Confusables data** for the look-alike check. | **Approved**: pin Unicode's `confusables.txt` in the repo, with its exact version, source link and checksum recorded (ADR 0061). Version follow-up above. |
| L35 | **Which installed apps count.** | **Also ~/Applications** (the user's Applications folder, including Chrome web-app shortcuts). Same rules as the other roots: real app bundles only, no symlinks, same nesting depth. LaunchTrust gains the same root (F191). |
| L36 | **App switches per task.** | **No cap.** Stop, Live end, task replacement, claims and F068's step cap still bound a runaway. |
| L40 | **Safari is a symlink.** On current macOS `/Applications/Safari.app` is a root-owned symlink into the Safari cryptex (`/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app`), so the "no symlinks" rule (L35) would drop Safari from the catalog and from LaunchTrust. | **Allow Apple's link only** (human, 2026-12-21, raised by the F191 contract review). Exactly one form: a top-level entry in `/Applications/` that is a symlink owned by root, whose fully resolved path is `/System/Volumes/Preboot/Cryptexes/App/System/Applications/<X>.app` (same `<X>`, depth 0). That cryptex directory is a resolved-only fifth root, in the catalog and in `LaunchTrust.allowedLocation`. The Apple-anchor signature rule is unchanged; every other symlink is still refused (ADR 0061, F191 Rev 1). |

### New open questions (2026-12-20)

| # | Question | Proposal (assumed until answered) | Blocks |
|---|---|---|---|
| L22 | **Sends: two answers.** You chose "only money and deleting ask" (sends just run) and also "sending possible out of the box, with the one tap". | **Sends on by default, behind one tap**, as a single named rule `always_confirm.send`; turning it into "just runs" later is a one-entry change plus tests (F187 step). | F187, F188 |
| L23 | **Quit** is in neither list (today always-confirm; F183's demo "quit Chrome"). | **One tap** until you say otherwise (safe side; F183's passing tests stay valid). Alternative: just runs (macOS shows its own save sheet; "Don't Save" is a delete tap). | F187 |
| L24 | **Typed text with a newline "just runs"**, but in a single-line field, a dialog or a chat compose box a line break *is* a send, which conflicts with sends behind a tap. | *(Revised after the security review, H4: allowlist instead of a messaging denylist.)* A line break just runs only in a multi-line text area of an app on the pinned editor list (`rules/`: TextEdit, Notes, Pages, Mail compose body, others by bundle id) or a web text area (AXTextArea, in_web true) outside a developer-tools or terminal context. Anywhere else it is judged like `keys return` (one tap). Terminals, code editors and IDEs are high-risk apps (one tap per action). | F187 |
| L25 | **Non-English UIs "just run"**, but the word lists are English-only, so "Löschen", "Senden" or "Kaufen" wouldn't be recognised as delete/send/pay. | Just runs, except language-independent signals still tap: a currency or price (spend, F188), the delete key chords and unplaced key combos, any unreadable or unnamed control inside a sheet, dialog, popover or consent page (grant, every language; security review M2/M6), controls the gate couldn't read (H1), Return outside a search field (send). README says so. Alternative: localised one-tap word lists (post-launch). | F187, F188, F169 |
| L26 | **Voice transcripts act without review.** F102's security review (L3) and an F120 note require reviewing a voice transcript before it can act in Live, because speech from a video or call is transcribed while the key is held. The wow path ("hold a key and say…") skips that. | A transcript captured while you hold the key acts like typed text; one-tap classes still tap; the transcript is shown in the task bar as it runs. *(Security review M5, spec S-7:)* no input is posted while the push-to-talk key (or any user key or button) is physically down, so a voice task's first act waits for its release; Esc can't be the push-to-talk key; double-Esc and the Stop button work during capture and while acting; pressing push-to-talk during a running task pauses it (S-9) until the new transcript replaces it (S-7a) or is dropped. Residual in ADR 0055. | F120, F102, F157, F167 |
| L27 | **Unsigned DMG: "right-click Open" no longer works.** Since macOS 15, Control-click → Open doesn't bypass Gatekeeper; users must use System Settings → Privacy & Security → Open Anyway (Apple, *Updates to runtime protection in macOS Sequoia*). Also, ad-hoc signed builds have no stable designated requirement (TN3127), so every update would reset Accessibility, Microphone and Input Monitoring. | README describes **Open Anyway**, not right-click Open. Ship the DMG signed with the **stable self-signed identity** (F106/F158 self-signed mode), not ad-hoc, so grants survive updates signed with the same certificate; the README still explains re-granting if they reset. | F158, F160, F169 |
| L28 | **Features in neither list.** F051 (merged with F050), F054 typing hold, F055 unreachable messages, F056 user takeover (spec S-9), F060 web focus-first, F111 avatar is the cursor (F152 depends on it), F166 timing card (F167 depends on it), F105 Stage Manager tip. | **F051**: joins the batched live session (merged with F050). **F054 → F056**: at the end of (b), because silent typing raises the cost of the agent typing while you use the same app (S-9 is non-negotiable). **F111** and **F166**: in (c), small, and their dependants need them. **F055, F060, F105**: deferred (F060 comes back if the demo's put into Chrome doesn't take). | order § 2.0 |
| L29 | **Undo covers text only.** "Undo for anything typed or changed": F063 restores text; archive, move, flag and toggles have no agent undo. | v1.0: the "did X" line (F190) names each non-text change and where; no undo for them. README says so. | F190, F169 |
| L30 | **High-risk apps** (Terminal, Installer, Script Editor, Automator, Shortcuts): today every action there asks. | **One tap per action** there (they run things, like grants); never-ask-twice limits repeats. After the security review (H4) the list also holds terminals, code editors and IDEs (e.g. iTerm2, Warp, Ghostty, kitty, WezTerm, Alacritty, VS Code, Cursor, Zed), pinned in `rules/risk.toml`; the loader refuses dropping them. | F187 |
| L31 | **Spec and brief wording.** The brief's non-goal "replaying without a model" and its confirmation wording ("asks before anything consequential") now differ from the spec. | You amend the brief; the spec already says the new thing. | none |

### Earlier open questions (2026-12-17 and 2026-12-18)

| # | Question | Proposal (assumed until answered) | Blocks |
|---|---|---|---|
| L1 | **Replay conflicts with a written non-goal.** Brief § 1 and spec § 6 list "replaying recorded tasks without a model" as a v1 non-goal. Your launch decision makes it the main differentiator. | You amend the brief. The planner amends spec § 6 and adds replay user stories and behaviours (spec B-x, S-1 already names replays) in the next planner pass. | F140 contract |
| L2 | **First agent's name and character** (Q1 is still open). | Build F152 with the placeholder and one swappable asset. Decide before the demo recording (F167). | F167, F177 |
| L3 | **Licence.** Progress log 2026-12-16 notes there's no LICENSE yet. | Pick MIT or Apache-2.0. Code of conduct: Contributor Covenant 3.0. | F171 |
| L4 | **How to bundle the brain.** Strangers won't have uv or Python. Shipping a relocatable CPython is a new dependency and needs your approval (workflow escalation rule). | python-build-standalone (latest release tag `20261215`, CPython 3.14 to match ADR 0002), install-only build, every Mach-O signed. The alternative is a frozen-binary tool, which is also a new dependency. | F159 |
| L5 | **Update check default.** The brief says "no telemetry". An update check still shows your IP to GitHub. | Opt-in, asked during onboarding, off by default. Notify only, never auto-install. | F161 |
| L6 | **Crash report delivery.** | No server. Reports stay local and are shown in full. Sending means the user presses Send, which opens a prefilled GitHub issue they review in their browser (or Copy). Off by default. | F162 |
| L7 | *(Obsolete 2026-12-20: no private beta.)* **Launch-bar thresholds.** What does "beta testers finish the 10-task suite without the human's help" mean in numbers? | At least 10 testers. At least 80% complete install, onboarding and the practice tasks unaided. They use their own model; the scripted mode is only for diagnosing setup. Every setup blocker found gets a fix or a README note. Per-task pass rate is reported but not gated. | F178 |
| L8 | **Saving skills.** A skill file stores typed text on disk. | Always kept in memory for "again". Written to disk only on an explicit "Save". Local only, deletable, never in Private mode, never from tasks with secure or credential steps. | F140, F141 |
| L9 | **Hero demo app.** | TextEdit (reset needs no AppleScript), plus FixtureApp as a fallback. Notes looks better, but resetting it needs AppleScript or extra AX work. | F165, F167 |
| L10 | **Stand-ins for blocked slice features.** F112 depends on F110 (parked). F115 depends on F113, which depends on F100 (deferred). F104 depends on F076 (vision, deferred). | Ship stand-ins: F153 confirmation pop-up, F154 model setup, F155 disclosure, F156 onboarding. F112, F113, F115 and F104 stay for after launch. The alternative is to un-park F110 or un-defer F076/F099/F100. | §2 step 4 |
| L11 | **F090 can't pass** until "L1 bench shows ttft reduction", and its note ties that to F099 (deferred). F102 depends on F090. | F139, a minimal offline `make bench`, satisfies F090's bench step. F099 stays deferred. | F102 |
| L12 | *(Obsolete 2026-12-20: no beta; v1.0 ships unsigned, L27.)* **Beta before the Developer ID arrives?** | The beta waits for the Developer ID, because testers shouldn't have to bypass Gatekeeper. If the ID is more than 2 weeks late, a self-signed beta goes to technical testers only, with written steps. | F163 |
| L13 | **Git history hygiene.** Commit metadata carries the author email. Docs and logs contain local paths. | Run F174. You decide whether to rewrite history or start the public repo from a squashed snapshot. | going public |
| L14 | **Default cloud planner** (Q10 still open). | Pick one after the F071 Live runs. The README lists every supported provider as bring-your-own-key. | F169, F167 |
| L15 | *(Amended 2026-12-20: Sends on behind one tap, Spends on behind one tap; F188.)* **Sends and Spends at launch.** There's no label editor (F109 deferred). The built-in profile has Sends and Spends off, so "send" tasks are denied, not asked. | Ship v1.0 with Sends and Spends off, and say so in the README. A one-toggle Sends switch (always confirm-gated) is a candidate post-launch feature. The F040 SPEND-stem proposal must land before any UI can turn Spends on. | README, demo choice |
| L16 | **Decisions made by the main session that you may reverse:** ADR 0011 (crash-replay of releases), ADR 0017 (Electron flag write allowed in Rehearsal), and "Secure Input ends Live" (progress 2026-12-17, F035). | Confirm all three in human batch A (§4). | F035, F065 |
| L17 | **Typed tasks in the app: target app and history.** F180 needs a rule for which app a typed task acts in, and whether typed tasks are kept. | The target is the app that was frontmost when the task bar opened, shown in the bar and changeable to another running app; never handcuffs itself. History keeps the last 10 tasks in memory only, cleared on Quit; nothing typed is written to disk (persisted history stays with F118, deferred). | F180 contract |
| L18 | **Does Live survive "a new task replaces the running one"?** Spec S-6 and F036 end Live on stop, and nothing in the spec covers a new command arriving mid-task. F180's busy rule currently disables submit while a task runs. | A replacement is a task cancel, not the global stop: the old task is stopped (streams, queue, confirmations cancelled, held input released, its tickets refused) and the Live period continues for the new task. Double-Esc and the Stop button still end Live. The planner amends the spec (new behaviour under § 4.4/§ 5) and F180's busy rule after your answer. | F185 contract |
| L19 | **Which surface runs the demo?** "Quit Chrome" with a confirm works in `hc run` once F183 passes. In the menu-bar app, confirm-class steps stay "cancelled" until F153, and voice needs F102 (app only). | Typed demo in `hc run --live` first (F049, F064, F060/F184, F183). Voice demo in the app after F102, F153 and F185. | demo order |
| L20 | **Browser combo boxes as search boxes (F186).** Your decision named "AXComboBox search role in browsers". Under the W3C Core-AAM 1.2 mapping, an ARIA combobox is AXComboBox with no subrole, so nothing in AX marks it as search. Only `searchbox` / `input type=search` gets AXTextField + AXSearchField. A search landmark (AXGroup / AXLandmarkSearch) is set by the page too. | AXComboBox counts only with subrole AXSearchField. A page's combobox-style search box (YouTube's in-page box among them) stays a send: denied with Sends off. The demo uses Chrome's address bar, which F186 covers. Alternative: also accept an AXComboBox inside an AXLandmarkSearch group (page-controlled, so weaker). | F186 contract |
| L21 | *(Reversed 2026-12-20: navigation in every profile, no tap; F186 note.)* **Does a search Return still ask when Sends is on?** F186 classifies it as navigation ("treated as navigation"), so with Sends on it loses today's always-confirm send card. | Navigation in every profile. The outcome is the same with Sends on or off, and other stages, such as unknown language, still ask. Alternative: keep the must-approve card in every profile. The app demo would then end "cancelled" until F153. | F186 contract |

---

## 1. Goal and launch bar

**Goal.** Ship **handcuffs v1.0**: a signed, notarized menu-bar app that anyone on macOS 26+ can install from a DMG. Push-to-talk or typing drives one named agent that works in their apps through Accessibility. It shows its character cursor, asks before anything consequential, and stops on double-Esc or the menu-bar Stop. Most important, it **replays a task it has done before, in milliseconds, with no model call**. The CLI (`hc`) stays the developer interface, documented in the README.

**The story.**
- "Do it once, it learns it, next time it runs in milliseconds with no AI."
- "Built by Claude Code agents, with every feature checked by an independent evaluator."

**Honesty note on "no AI".** A clean replay makes no planner call. With the default offline decision checks (Q9) it also makes no decision-model call. If the user routes decisions to a model, the risk check can still call it during a replay. F147 counts and shows those calls, so the claim stays true per run, not just in marketing.

**Revised goal (2026-12-20).** A **public preview**, unsigned: an ad-hoc or self-signed DMG (L27), no Developer ID, no notarization, no private beta. The target experience: hold a key and say "search Chrome for flights to Goa", the visible cursor does it, then "again" replays it in milliseconds with no model. The agent is **smooth by default**: it just does ordinary things and asks once, with one tap, only for money, deleting, grants and sends (spec S-4/S-4a, ADR 0055).

**Launch bar (2026-12-20, replaces the two-part bar below):** every feature in § 2.0 groups (a), (b) and (c) has `passes: true` (F178, relaxed). No beta-tester gate.

*Superseded launch bar (2026-12-17), kept for history:*
1. Every feature in the v1.0 slice (§2, steps 1–7) has `passes: true`.
2. Private-beta testers on the signed build finish the 10-task practice suite (F164) without the human's help, at the thresholds in L7 (F178).

Launch day: tag v1.0 (preview), publish the DMG and its checksum, make the repo public (after L13). The good-first issues (F172) and the launch article (F170) are after launch (2026-12-20).

---

## 2. The ordered slice

### 2.0 v1.0 order from 2026-12-20 (supersedes the order of § 2.1–§ 2.7)

The lanes in § 2.8 still decide what can run in parallel (3–4 builds, never two in one lane). "Planner addition" items are not in the human's list; each is flagged in L28 and drops out if the human says so.

**(a) Land the in-flight work**

| Order | Item | Notes |
|---|---|---|
| a.1 | F066 streaming dispatch | In flight (brain-session). Its F067 hand-off notes stand. |
| a.2 | F185 new task replaces the running one | In flight. Never-ask-twice approvals (F189) die with the replaced task. |
| a.3 | F186 search boxes aren't sends | In flight. **Changed:** L21 reversed, so step 12 takes the parity wording (feature note). |
| a.4 | F153 confirmation pop-up | In flight. **Changed:** after F187 the pop-up only ever shows one-tap cards; the countdown stays tested but unreachable (feature note). |
| a.5 | **Batched live session "L"** (§ 4): F049, F050 (+ F051, planner addition), F053, F057, F058, F061, F062, F069, F074, F101, F102, F107, F154, F165, F179, F180 | One human sitting closes all merged-but-unchecked manual steps. Checklist written to progress.md before the sitting. |

**(b) Wow path**

| Order | Item | Depends on | Lane | Notes |
|---|---|---|---|---|
| b.1 | **F187 smooth confirmations** (new) | F038, F039, F040, F045, F046, F137, F186 | brain-safety | Starts as soon as F186 merges. Security review. |
| b.2 | **F188 Sends and Spends on, one tap** (new) | F187, F108, F040 | brain-safety | Money reading becomes a spend tap before Spends turns on. Security review. |
| b.2a | **F191 app catalog → F192 launch any app → F193 the task follows the app** (new, human decision 2026-12-21, ADR 0061) | F191: F002, F028, F042, F049 · F192: F191, F187, F041, F042, F047 · F193: F192, F053, F066 | F191: protocol (bump), then client + brain core · F192: brain-safety, after F188 · F193: brain-session, serial with F067/F068/F189 | Live finding 2026-12-21: "open google chrome" from FixtureApp was denied `launch-not-allowed`. **Risky lane** for all three: one contract review round, full evaluation (mutants on the safety code), security review. F191 can start now, in parallel with F188. L32–L36 answered 2026-12-21 (~/Applications included, no switch cap, look-alikes refused, confusables pinned). |
| b.3 | F067 failure handling → F068 turn loop | F066, F061 → F067 | brain-session | Serial. |
| b.4 | F120 Live switch (one click, F120 note) → F121 permission loss | F101, F036, F035 → F120, F033 | app + client-safety | Security review. |
| b.5 | fix-f053-activation | F053 | client-reach | Fix branch from batch B (bring-forward didn't activate live). |
| b.6 | F063 undo command | F062, F048 | brain-act | Removes the pre-undo typing guard (`deny.live_typing_no_undo`). Stand-in for cards (S-4a). |
| b.7 | **F189 never ask twice** (new) | F187, F183, F185, F068 | brain-safety + brain-session | After F068. Security review. |
| b.8 | **F190 "did X" line + Undo in the task bar** (new) | F180, F061, F063 | app (+ brain-session for the line) | Stand-in for cards (B-22). |
| b.9 | Replay: F140 → F142, F143 (parallel) → F141 → F144 → F145, F147, F148 → F149 | as in § 2.2 | replay-lib, brain-session, cli | F146 deferred: a failed step halts the replay with its reason. |
| b.10 | F157 skills in the app | F144, F147, F101, F102, F153 | app | "again" by voice or typing. |
| b.11 | F106 stable signing | F101 | release | Needed by F158's self-signed mode (L27). |
| b.12 | F054 → F056 typing hold, user takeover (planner addition, L28) | F052, F049 → F031, F054 | client-reach + brain-session | Spec S-9. |

**(b2) Everyday voice tasks in any app: capability gap plan** (human direction 2026-12-21: "almost everything, by voice… every app reachable apart from the never-allowed ones")

Rules for the whole group: the hard denies (S-3) and the one-tap classes (pay, delete, send, quit, grant, high-risk apps, unreadable facts) don't change. Voice adds no path of its own: a final transcript is a task on F180's submit path (F102), so each row reaches voice as soon as it works typed. Order: what unblocks the most common voice tasks first. **Risky** = input or gate work (one contract round, full evaluation with mutants on safety code, security review). **Light** = no input or gate change (one light evaluator pass).

| Order | Item | Unblocks | Depends on | Lane | Risk |
|---|---|---|---|---|---|
| v.1 | **F188** Sends and Spends on (already b.2) | Blocker 2: taps in Chrome and other unknown-language UIs. With all four labels on, the label stage allows before reading anything, so `label.unknown` is gone. What remains is F187's: unreadable facts tap, unnamed controls tap only in modals. No new feature needed; an acceptance row is noted on F188. | F187, F108, F040 | brain-safety | risky |
| v.2 | **F194 keys judged against a fresh focus** (new) | Blocker 3: every search and address-bar Return after a `put`, and cmd+l / cmd+t after a tap, which today hit `deny.secure_field` (secure-unknown) on the stale pre-put focus. **Smaller than F068 and can land first:** armed Live already observes before each keys step; only the gate's focus view ignores that observation. F068's fresh-turn path still works when it lands. | F050, F186, F187 | brain-session, before F067 | risky |
| v.3 | **F191 → F192 → F193** open and switch apps (already b.2a) | Blocker 1: one app per task. "Open Chrome and…", "switch to Notes and…" | see b.2a | protocol/client/brain-core → brain-safety → brain-session | risky |
| v.4 | **F195** closing tabs and windows just runs (new; L37) | Blocker 5: "close this tab", "close the window" without a card. Quit keeps its tap. | F187, F183 | brain-safety, after F192 | risky |
| v.5 | **F060** web fields focus-first (un-deferred), then **F184** keystroke fallback only if F060's Live check shows web fields still ignore AX writes | Blocker 4: writing inside web pages (Gmail compose, web forms, a page's own search box). Native fields and Chrome's address bar already work. | F058 · F060, F064, F062 | client-act | risky |
| v.6 | **F181** scroll executor (un-deferred) | Blocker 4: "scroll down" and reading long pages; today the client answers scroll as unsupported | F049, F050, F057 | client-act, after F060 | risky |
| v.7 | **F196** menu command (new) | Blocker 6 and most app commands: Music "Controls > Play", Spotify "Playback > Play/Pause", next track, File > New Window, Close Tab, in any app, per app and claim-respecting, no event posting. Starts with a read-only background-menu probe. | F049, F050, F057, F187 | client-act + lang + brain-safety rows | risky |
| v.8 | **F198** everyday voice task suite (new) | Blocker 7: proves the voice path reaches all of the above; tracks each blocked row by feature id. Rows turn green as v.4–v.7 pass. | F102, F185, F188, F193, F194 | tests only | light |
| v.9 | **F182** pick executor (un-deferred) | Popups and pickers ("set the size to large"), less common in voice | F049, F050, F057 (after F196, shared menu code) | client-act | risky |
| v.10 | ~~**F197** media keys~~ DROPPED (L38 answered: through the music app, F196) (new; L38) | Global play/pause/next for a claimed media app; only if L38 says yes and a documented API exists, otherwise dropped in favour of F196 | F064, F187, F196 | client-input | risky |

Lane notes: F194 takes the next brain-session slot (before F067; F193 and F189 follow serially). F195 queues behind F188 → F192 in brain-safety. Client-act runs F060 → F181 → F196 → F182 serially (same executor files); F184 slots in after F060 only if needed. F198 can start as soon as its dependencies pass and runs in parallel with everything. Already in place: voice (F102, batch L), task replacement (F185), quit with one tap (F183), undo (F063, b.6), "again" (b.9).

**(c) Installable**

| Order | Item | Notes |
|---|---|---|
| c.1 | F158 → F159 → F160 | Unsigned: ad-hoc or self-signed (proposal: the stable self-signed identity, L27). Developer ID mode stays in the switch, untested until an ID exists. F159 still needs L4 approval. |
| c.2 | F103 → F156 onboarding | |
| c.3 | F111 (planner addition, L28) → F152 identity with the placeholder name | L2 answered: placeholder for v1.0. |
| c.4 | F155 privacy disclosure | |
| c.5 | F166 timing card (planner addition, L28) → F167 demo kit | F167's hero take is the wow sentence above. |
| c.6 | F169 README | Explains Open Anyway (L27), the permission re-grant, smooth-by-default (what asks, what doesn't, the ADR 0055 residuals). Reads without the deferred F168/F150/F073 sections (feature note). |
| c.7 | F171 LICENSE (MIT), CONTRIBUTING, SECURITY, CODE_OF_CONDUCT | |
| c.8 | F178 launch-bar check (relaxed) | (a)+(b)+(c) pass; no beta. |

**Deferred past launch (2026-12-20):** *(2026-12-21: F181 and F182 un-deferred, F060 un-deferred and F184 conditional, all in (b2).)* F146; ~~F181, F182, F184,~~ F097; instant commands other than "again" (F091 beyond F143); F071, F073, F099, F100; F161, F162, F163, F164, F168; F070; vision beyond capture F075–F083; multi-agent F122–F135; F170, F172, F173; F059. Follow-on effects: F150 (needs F071 and F146) and F172 are out; F055, F060 and F105 are out unless L28 says otherwise.

### 2.1–2.7 Original order (2026-12-17; superseded by § 2.0, kept for lanes and history)

Legend: **E** = existing feature, **N** = new (F136–F178). "Ready" = all dependencies pass today. Lanes are explained in §2.8.

### Step 1: critical path (core loop, Live, undo)

Prerequisites folded in from logged proposals. These run first because F036 can't safely pass without them.

| Order | Feature | E/N | Depends on | Lane | Notes |
|---|---|---|---|---|---|
| 1.1 | F035 refuse Live without a healthy stop tap | E | F031, F033 | client-safety | **Ready.** |
| 1.2 | F136 arm/disarm direction fix + `arm_result` | N | F002, F003 | protocol | **Ready.** Planner proposal from the F035 contract. Must merge before F036. |
| 1.3 | F137 always-confirm class "grant" | N | F038, F047 | brain-safety | **Ready.** F047 MEDIUM, a Live prerequisite on F036. Amends spec S-4. |
| 1.4 | F138 trusted action line on confirm cards | N | F043, F044 | brain-safety | **Ready.** Live prerequisite (1) on F036. Run after F137 (same files). |
| 1.5 | F036 Live arming | E | F035 (+ F136, F137, F138 by order) | client-safety + cli | Its contract must also cover the other F036 notes: stale-focus rule, delayed release retry. The "right before input is posted" notes moved to F179. |
| 1.5a | F179 Live pre-act hardening | N | F036, F026, F043 | brain-session + client-reach (+ protocol bump) | Split from F036 (its sprint § 7.2). Real executable path for host resolution, target-app language from the client, re-observe focus after a blocking ask/confirm wait, visibility re-check from a source the app can't control. Must pass before F049. |
| 1.6 | F052 bring-forward (client) | E | F026 | client-reach | **Ready.** Parallel with 1.1–1.5. |
| 1.7 | F049 client last-line checks | E | F036, F037, F024, F026, F179 | client-act | |
| 1.7a | F183 Live must-approve confirm in `hc run` | N | F049, F043, F137, F138, F179 | brain-session | F049 proposal P2, pulled forward from F068 for the demo ("quit Chrome"). Must-approve only; heads-up shown as must-approve until F153. F068 absorbs it. |
| 1.8 | F053 bring-forward through the gate | E | F052, F048, F017 | brain-session | Q11 is answered (on by default, disclosed). |
| 1.9 | F050 re-verify · F051 reach per step · F054 typing hold · F064 keys | E | F049 (+F052) | F050/F064 client-act; F051/F054 client-reach | F050 then F064 serially (same act handler). F051 and F054 can run in parallel with them. |
| 1.10 | F057 press + readback · F058 range insert | E | F049, F050 | client-act | Serial: both edit the act executor. |
| 1.10a | F181 scroll executor → F182 pick executor | N | F049, F050, F057 | client-act | F049 proposal P1. Not needed for the demo (priority 2); take after F059/F060 unless a slot is idle. |
| 1.11 | F059 replace · F060 web focus-first · F062 undo journal | E | F058 | client-act / brain-act | F062 (brain) runs in parallel with F059/F060 (client). |
| 1.11a | F184 keystroke typing fallback | N | F060, F064, F062 | client-act | F049 proposal P3. Only after F060's focus-first write is read back unchanged. Demo's YouTube search if F060 alone doesn't take in Chrome. Security review. |
| 1.11b | F186 search boxes aren't sends | N | F040, F038, F039, F137, F064 | protocol (subrole/in_web) → brain-safety; fixture | Human decision 2026-12-18. Demo-critical: the app's "search YouTube" Return was denied with Sends off. Security review. L20, L21. |
| 1.12 | F061 verify outcome model | E | F057, F058 | brain-act | |
| 1.13 | F066 streaming dispatch | E | F011, F034, F049 | brain-session | Can start right after F049, in parallel with 1.9–1.12. |
| 1.14 | F055 unreachable messages · F056 user takeover | E | F051 / F031, F054 | brain-session / client-reach | |
| 1.15 | F063 undo command | E | F062, F048 | brain-act | |
| 1.16 | F067 failure handling → F068 turn loop | E | F066, F061 → F067 | brain-session | Serial. Carries many notes: declined-turn discard, decision-check hand-offs, focus re-observe. |

### Step 2: Replay MVP (new; after the turn loop)

All replay features live in a new brain area (`hc/skills/`) plus the `hc/session/replay.py` path that F048 reserved. Only F144 and F146 touch session code.

| Order | Feature | E/N | Depends on | Parallel? |
|---|---|---|---|---|
| 2.1 | F140 skill file format + storage | N | F061, F108 | Can start in wave 2, once F061 passes, before F068. |
| 2.2 | F143 trigger matcher ("again", trigger phrases) | N | F140 | Parallel with 2.3 and 2.4. |
| 2.3 | F142 re-resolution by fingerprint (then unique descriptor) | N | F050, F140 | Parallel. |
| 2.4 | F141 recorder (verified steps only, explicit save) | N | F068, F140 | Parallel with 2.2 and 2.3. |
| 2.5 | F144 replay executor through the gate | N | F141, F142, F143, F048, F034, F042 | Serial (session). |
| 2.6 | F145 per-step verification | N | F144, F061 | Serial. |
| 2.7 | F147 replay timings + "no model" proof · F148 replay red-team | N | F144 (+F047) | Parallel with 2.6. |
| 2.8 | F146 model repair of a failed step | N | F145, F067 | Serial (session). |
| 2.9 | F149 CLI surface (`hc replay`, `hc skills`) | N | F144, F147, F036 | Parallel with 2.8 (cli files). |

Constraints that hold for every replay feature (they're in the test steps):
- Replay goes through `Session.submit`, so it gets the same gate, a one-shot HMAC ticket and the client's last-line checks. It's registered in F048's action-path guardrail.
- Targets are re-resolved by fingerprint from a fresh observation every step. Never by old ref or coordinates.
- Stop, Private mode and permission labels behave exactly as they do for the planner.
- Sends, spends, deletes and grants ask **on every replay**. Consent is never stored in a skill.

### Step 3: proof

| Order | Feature | E/N | Depends on | Notes |
|---|---|---|---|---|
| 3.1 | F069 character cursor overlay | E | F049 | Needed by F071. Overlay lane, parallel from wave 2. |
| 3.2 | F139 minimal launch bench (`make bench`) | N | F016, F084 | **Ready.** Closes F090's bench step (L11). |
| 3.3 | F071 fixture task suite (10 tasks) | E | F068, F069, F060, F064 | Live leg is human-gated. |
| 3.4 | F150 suite replay leg: first-run vs replay timings | N | F071, F146, F147, F139 | Live leg is human-gated. |
| 3.5 | F073 L2 latency on FixtureApp | E | F071, F052 | Human-gated. |

### Step 4: product (menu-bar app)

| Order | Feature | E/N | Depends on | Notes |
|---|---|---|---|---|
| 4.1 | F101 menu-bar shell | E | F035, F036 | Opens the app lane. |
| 4.1a | F180 menu-bar task input | N | F101 | Typing a task in the app (US-1). Must land before F102 and F157, which reuse its submit path and result lines. Adds app-channel messages (separate schema family, not the protocol lane). L17. |
| 4.1b | F185 new task replaces the running task | N | F180, F034, F049 | Demo need. Changes F180's busy rule (L18). Must land before F102 so voice gets it. Touches app and brain-session lanes; protocol lane too if the cancel needs a new message. Security review. |
| 4.2 | F090 warm connections (close) | E | F084 (+F139 output) | Merged; needs only the bench evidence. |
| 4.3 | F103 Accessibility onboarding · F106 stable dev signing · F107 Keychain | E | F101 (+F087) | Parallel; separate files. F106's text says "ADR 0007", but that number is taken (decision timeout), so use the next free ADR number. |
| 4.4 | F120 Live switch → F121 permission loss | E | F101, F036, F035 → F120, F033 | Serial. |
| 4.5 | F102 push-to-talk | E | F101, F093, F090 | Carries the F093/F094 notes: non-blocking send/onStatus, ticker, hello capabilities. |
| 4.6 | F111 avatar is the cursor · F152 minimal identity (menu bar + cursor) | E / N | F069, F108 / F101, F108, F111 | The minimum of F109–F111 for a consistent look. F109 and F110 stay out. |
| 4.7 | F153 confirmation pop-up v1 (stand-in for F112) | N | F101, F069, F043, F044, F138 | Required before heads-up confirmations reach the turn loop (F044 security note). |
| 4.8 | F154 model setup (stand-in for F113) → F155 privacy disclosure (stand-in for F115) | N | F101, F107, F088 → F154 | |
| 4.9 | F156 AX-only onboarding (stand-in for F104) | N | F103, F035 | No Screen Recording in v1.0. |
| 4.10 | F070 overlay notices | E | F069, F053, F056 | |
| 4.11 | F157 skills in the app (save, "again", list, timings) | N | F144, F147, F101, F102, F153 | |
| 4.12 | F151 decision calls in the cost meter | N | F092, F116 | **Ready.** Small; fills an idle slot. Planner proposal from F092. |

### Step 5: installer and updates

| Order | Feature | E/N | Depends on | Notes |
|---|---|---|---|---|
| 5.1 | F158 release signing switchable by config | N | F106 | Ad-hoc, self-signed or Developer ID, plus notarize on/off, all by config. Also sets the real bundle id (replaces the `dev.handcuffs` placeholder, F018 note). |
| 5.2 | F159 bundled brain runtime | N | F101, F158 | Needs L4 approval. |
| 5.3 | F160 notarized DMG (`make dmg`) | N | F158, F159 | Notarized only in Developer ID mode; otherwise labelled "not notarized". |
| 5.4 | F161 basic update check (opt-in) | N | F101 | Parallel. |

### Step 6: launch readiness

| Order | Feature | E/N | Depends on | Notes |
|---|---|---|---|---|
| 6.1 | F171 LICENSE, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT · F173 CHANGELOG · F174 hygiene check | N | — / — / F087 | **Ready** (F171 waits for L3). Docs lane, fills idle slots from wave 0. |
| 6.2 | F172 issue/PR templates + good-first issues | N | F171 | |
| 6.3 | F165 `make demo` reset · F166 on-screen timing card | N | F027 / F069, F147 | |
| 6.4 | F168 compatibility survey (works / doesn't work yet) | N | F029, F071 | Human-gated (real apps, read-only, plus throwaway Live). |
| 6.5 | F167 demo kit and hero take | N | F165, F166, F157, F102, F152 | Human-gated recording. Real model, Live, no fake mode, speed-ups labelled. |
| 6.6 | F169 README for strangers → F170 launch article | N | F167, F168, F150, F073, F160 → F169 | |
| 6.7 | Post-launch follow-ups, planned only: F175 one more app · F176 end-of-speech (F094) · F177 name addressing (F096) | N | see features.json | **Not built before launch.** Each ends in a demo clip. |

### Step 7: private beta, then the launch bar

| Order | Feature | E/N | Depends on | Notes |
|---|---|---|---|---|
| 7.1 | F162 opt-in crash and error reports | N | F101, F087 | Exact report contents are in the feature. Nothing leaves the Mac without the user pressing Send. |
| 7.2 | F163 beta kit (beta label, Discussions feedback, docs/beta.md) | N | F160, F162 | |
| 7.3 | F164 practice tasks in the app | N | F150, F160, F120 | What testers run for the launch bar. |
| 7.4 | F178 launch-bar check | N | F163, F164, F169 | Human sign-off. |

**Beta logistics.** One signed build goes to 10–30 testers. Feedback goes through GitHub Discussions (a "beta" category). There is no telemetry; crash reports are opt-in (F162).

### 2.8 Lanes and file-conflict risk

Run at most one feature per lane at a time unless the table says otherwise. Up to 3–4 lanes run in parallel.

| Lane | Main files | Features (in order) | Conflict notes |
|---|---|---|---|
| client-safety | `HCStop`, `HCClient/ClientApp.swift`, `SessionGuard` | F035 → F036 → F121 (client part) | F036 also touches the CLI. **ClientApp.swift is the hottest file:** F036, F049, F054, F056, F064, F069 and F102 all wire into it. Rebase often and keep the wiring diffs small. |
| client-act | `HCClient` act handler, `HCAccess`, `HCInput` | F049 → F050 → F064 → F057 → F058 → F059/F060 → F184 → F181 → F182 | Strictly serial. F184 (demo) before F181/F182. |
| client-reach | `HCReach`, `HCWatch` | F052 → F179 (client part) → F051, F054 → F056 | Parallel with client-act, except where both edit the ClientApp wiring. |
| brain-safety | `hc/safety/*`, `rules/*.toml` | F137 → F138 | Both touch the always-confirm path and the confirm card. |
| brain-act | `hc/act/*` | F062 → F061 → F063 | F061 also feeds the session. |
| brain-session | `hc/session/*`, `hc/cli/run_cmd.py` | F179 (brain part) → F053 → F183 → F066 → F055 → F067 → F068 → F144 → F145 → F146 | **Hottest brain area.** Strictly serial. F141 also touches the session, so schedule it right after F068, before F144. |
| replay-lib | `hc/skills/*` (new) | F140 → F142, F143 (parallel) | No conflict with the session lane until F144. |
| protocol | `protocol/`, `brain/hc/wire`, `HCProtocol`, `Bridge` | F136 → F179 (target-app language field) → (F166 if it adds a field) → (F102 if speech-end timing is added) | Serialize protocol bumps; `protocol/CHANGELOG.md` conflicts otherwise. |
| app | `HCMenuBar/*` | F101 → {F180, F103, F106, F107} → F185 (its brain part takes a brain-session slot; never concurrently with another brain-session feature) → F120 → F152, F153, F154 → F155, F156, F161, F162 → F102 → F157 | Two at a time if they touch different view files. |
| overlay | `HCOverlay` | F069 → F111 → F070 → F166 | |
| release | `Makefile`, `scripts/release/*`, entitlements | F158 → F159 → F160 | Independent of code lanes. |
| docs | repo root, `docs/`, `.github/` | F171, F173, F174 → F172 → F165 → F168 → F167 → F169 → F170 | Idle-slot filler. Batched evaluator pass (§6). |

---

## 3. Timeline (build-days and waves)

*2026-12-20: the waves and counts below are from the 2026-12-17 plan. The new scope is about 16 in-flight/batch items plus 36 build items in § 2.0 (b) and (c), including the four new features, the activation fix and the planner additions; at the 2026-12-17 pace assumption (3.5 in parallel, about a day each) that is roughly 10–14 build-days after (a) lands, bounded by the serial chain F067 → F068 → F141 → F144 → F145 → F157, with the human sittings (batch L and two later ones) as the main schedule risk. The planner will redo the wave table if the coordinator wants dates.*

**Assumptions.**
- A feature takes about **0.5–1.5 days** of agent wall time, including contract, evaluator and security review.
- 3–4 features run in parallel.
- Docs and hygiene features are about half that.

**Observed pace is faster but not comparable.** 2026-12-16 to 2026-12-17 closed about 57 features. Those were mostly offline brain work with no human gates. The remaining work is mostly Live, UI and packaging, where every feature has a human-present step. The plan uses your figure.

**Size of the remaining slice.**
- 34 existing features (the 21-feature critical path, F069, F070, F071, F073, F090 and the app items).
- 42 new pre-launch features (F136–F174, F178, F179 and F180).
- In total about **76 features, roughly 66 "full-size equivalents"** after counting docs as half.
- Throughput estimate: 66 ÷ 3.5 parallel × 1.0 day ≈ **19 build-days** (range 10–31).
- Critical path: F035 → F036 → F179 → F049 → F050 → F058 → F061 → F067 → F068 → F141 → F144 → F145 → F146 → F150 → F164 → F178. That's 16 sequential features ≈ **8–24 build-days on its own**.
- Human gates sit on that path at F036/F049 (first Live), F071/F150 (Live suite) and F160 (Developer ID).

| Wave | Build-days (central) | Builds | Ends with |
|---|---|---|---|
| **W0 Unblock** | 0–2 | F035, F136, F137 → F138, F052, F139, F151; docs: F171 (after L3), F173, F174 | **Human batch A** (§4) |
| **W1 Arm** | 2–6 | F036 → F179 → F049; F053; F090 close; F101 starts right after F036 | First Live arming possible |
| **W2 Act** | 6–12 | F050 → F064 → F057 → F058 → F059/F060; F051, F054; F062; F061; F066 (from F049); F069; app: F180, F103, F106, F107, F120; F140 once F061 passes | **Human batch B**: first Live on FixtureApp |
| **W3 Loop** | 12–16 | F055, F056, F063, F067 → F068; F070, F111, F152; F121; F153, F154, F156, F102; F142, F143; F158 | Turn loop done |
| **W4 Replay** | 16–21 | F141 → F144 → F145 → F146; F147, F148, F149; F071; F155, F157; F159, F161, F162; F165, F166 | **Human batch C**: F071 + F150 Live, F073 |
| **W5 Package + proof** | 21–25 | F150, F073; F160 (self-signed until the ID arrives); F163, F164; F168; F172 | Release candidate (RC) DMG |
| **W6 Story** | 25–28 | F167 (recording), F169, F170; fixes from the RC | **Human batch D**: RC install, notarization, demo take |
| **Beta** | +7 to 14 calendar days | F178; fixes in parallel (severity-ordered) | Launch bar met |

**Rough calendar.** Counting from 2026-12-17, the build reaches an RC in about **4 weeks** (range 2.5–6). The beta adds 1–2 weeks, so launch lands around **late January to mid-February 2027**.

**Uncertainty, honestly.**
- The two biggest unknowns are outside the build: when the **Developer ID** arrives (it gates the signed beta, L12) and **human batch latency**. Each batch that slips a day slips the critical path a day.
- Technical unknowns that could add days: notarizing an embedded Python runtime (R5), first-time Live behaviour of postToPid and AX writes on real apps (F049/F064 notes), and replay brittleness (R8).
- If the observed offline pace carries over, W0–W3 could compress by about a third. W4–W6 won't compress much.

---

## 4. Human-gated steps, batched

Each batch is one session with the human. Agents prepare an exact checklist (commands, expected output, what to record) in `docs/progress.md` before the batch.

**Before every batch** (Stage Manager and Space pitfalls seen on F029, F065 and the spike):
- FixtureApp must be on the current Space.
- The host editor must not be full-screen.
- Stage Manager must be off, or the target activated once (that visibly takes focus; record it).
- No Live actions outside FixtureApp or self-made `handcuffs-*` throwaway targets.

| Batch | When | Items |
|---|---|---|
| **L: land the in-flight work (2026-12-20)** | Right after (a.1–a.4) merge | One sitting for every merged-but-unchecked manual step: F049, F050/F051, F053 (after fix-f053-activation if it is ready; otherwise record the failure), F057, F058, F061, F062, F069, F074, F101, F102 (MB1 rerun after fix-mic-entitlement), F107, F154, F165, F179, F180. Agents write the exact checklist (commands, expected output, what to record) into progress.md first. FixtureApp and self-made `handcuffs-*` targets by default; real apps incl. Chrome allowed per the human's 2026-12-18 rule, still gated and announced. Later live checks (F120, F121, F063, F187, F189, F190, replay, F160, F167) batch into one more sitting at the end of (b) and one at the end of (c). |
| *Batches A–E below are the 2026-12-17 plan; C's F071/F150/F073/F168 and all of E are deferred (no beta).* | | |
| **A: pending now** | Wave 0, as soon as possible | **F029** live observe: visible FixtureApp → exit 0, fenced table, walk < 300 ms, Reach.check < 20 ms, Accessibility-off message, minimized/fullscreen/other-Space lines (F029 notes). **F030** Rehearsal smoke run from Terminal and Cursor (F030 notes). **F074** `hc-capture-check snap --runs 5` and `occlusion` with Screen Recording granted. **F065** ElectronLike fixture check, opened on stage (contract Rev 3 item 8). **F093** `hc-stt-check listen` after installing the speech assets. **Confirm** ADR 0017's Rehearsal write decision, ADR 0011, and "Secure Input ends Live" (L16). Answer the open questions L1–L16 that you can. |
| **B: first Live** | End of W2 | Manual Live steps of F057 (Increment → +1, frontmost unchanged), F058 (rich text keeps bold), F060 (FixtureApp web form + Safari fixture page), F061 (`--lying-set` → failed), F064 (cmd+n, frontmost unchanged), F069 (cursor visible, clicks pass through). F036 arming phrase walk-through. F035 tap-health check with a dead tap. |
| **C: proof** | End of W4 | **F071** `hc suite fixture --live`; **F150** the replay leg with first-run vs replay timings; **F073** `make bench-l2` (≥ 50 samples each); **F168** compatibility survey (read-only plus throwaway Live). Pick the default planner (L14). |
| **D: release candidate** | W6 | DMG install on a clean macOS user account (F160, F156, F163 walk-through). **Developer ID**: once the ID is issued, switch F158 to Developer ID mode and run notarization, stapling and the `spctl` checks. **F167** hero demo take (real model, Live). README read-through as a stranger. |
| **E: beta management** | Beta period | Invite 10–30 testers, open the Discussions beta category, triage feedback twice a week, decide fixes, sign off F178. Launch day: make the repo public (after L13), publish the DMG and the article, file the good-first issues. |

**Developer ID: no code waits on it.** Enrollment runs in parallel. F158 makes signing and notarization a config switch, so the build stays in self-signed mode until the ID exists, and every artifact says which mode built it.

---

## 5. Deferred until after launch

| Area | Features | Note |
|---|---|---|
| **Added 2026-12-20 (human)** | F146, F181, F182, F184, F097, F091 (beyond "again"), F071, F073, F099, F100, F161–F164, F168, F070, F075–F083, multi-agent, F170, F172, F173, F059 | Each feature's notes say "DEFERRED past v1.0 (human 2026-12-20)". F150 follows (depends on F071, F146). The no-beta decision removes F163/F164 and the beta logistics. |
| Multi-agent | F122–F135 (incl. F133 MCP) | Agent ids and claims still flow through every path (CLAUDE.md). |
| Vision for apps without accessibility | F074–F083 | F074 is merged; its manual check stays in batch A to close it. F076 is the reason for the F156 stand-in. v1.0 doesn't request Screen Recording. |
| Extra benchmarks | F099, F100, F134, F135 | F139 covers only what F090 and the README need. |
| Personality and voice polish | F109, F110 (parked), F119, F114 | F112 and F115 stay as the persona-aware and picker-backed versions of F153 and F155. |
| Model picker with numbers | F113 | Needs F100. F154 is the stand-in. |
| Name addressing | F096 | Post-launch follow-up C (F177). |
| End-of-speech detection | F094 | Built and parked. Post-launch follow-up B (F176). |
| History cards | F118 | |
| Model-download consent screen | F117 | No download exists in v1.0: decisions are offline heuristics and speech is on-device. |
| Not in the slice, not explicitly deferred | F091 instant commands, F097 find, F105 Stage Manager tip, F072 Electron cost, F065 Electron probe (closes via batch A), F104/F112/F113/F115 (replaced by stand-ins for launch) | "again" is handled by the replay matcher (F143). When F091 lands, its "again" must route to F143/F144, not re-plan. F105 is cheap; take it if a slot is idle, since Stage Manager confuses new users (R11). |

---

## 6. Process rules for the launch

These add to `docs/workflow.md`; they don't replace it.

1. **Review severity.** HIGH and MEDIUM findings from the evaluator or security reviewer still block. LOW findings go to a backlog note (`docs/backlog.md`, one line each: date, feature, finding, suggested fix) and don't block closing.
2. **3–4 parallel builds**, one per lane (§2.8). Never two features in one lane at once.
3. **Batched manual checks.** Manual steps are collected per batch (§4). A feature waiting only on its manual step is "merged, pending batch X" with the exact checklist in its notes, and the lane moves on.
4. **Review depth.**
   - Critical path (step 1), replay (step 2), safety and privacy features (F137, F138, F144, F148, F153, F155, F156, F158–F162, and from 2026-12-20 F187, F188, F189, F190; from 2026-12-21 F191–F197 and the un-deferred F060, F181, F182, F184; F198 is tests only and gets the light pass) and anything touching input, capture, permissions, the gate, model I/O, network, secrets or file writes get the **full evaluator plus a security review per feature**.
   - Docs and repo hygiene (F165, F167–F173) get **one batched evaluator pass** per wave.
   - F174 and F162 always get a security review.
5. **Sprint contracts as usual.** For stand-ins, the contract names the feature it stands in for and which of that feature's test steps it covers. **From 2026-12-20 (human):** a feature that touches neither input posting nor the gate (docs, release scripts, UI that only displays, replay library code before F144) gets **one** contract review round; the evaluator's single round may still ask for changes, which the builder makes without a second review. Features touching input, the gate, tickets, Live arming, permissions, model I/O, secrets or file writes keep the normal rounds. The security review stays mandatory wherever rule 4 says so. Manual checks are batched (§ 4, batch L and two later sittings).
6. **Never edit existing feature entries** except `passes`, `evidence` and `notes`. New needs go to `progress.md` for the planner.

---

## 7. Risks and mitigations

| # | Risk | Mitigation |
|---|---|---|
| R1 | **arm/disarm direction is inconsistent** (plan § 3 says brain→client, the code lists them client→brain, and there's no "arm refused" reply; F035 contract). If F036 builds on it, Live arming could be decided on the wrong side. | F136 lands first. A missing `arm_result` is treated as refused (fail closed). |
| R2 | **The test suite already takes more than 2 minutes** (the workflow budget is < 2 min). Slow suites slow every sprint and tempt skipping. | Gardening item in W0. Profile with `pytest --durations=30`. Move the schema↔model differential test and the slow Swift corpus regeneration behind `make test-full`, which still runs before every merge, and keep `make test` under 2 min. Parallel pytest needs a new dependency, so it needs approval. Changing the budget needs an ADR. |
| R3 | **Machine load from parallel builds** (load averages 30–130 caused timing flakes: F038, F081, F040 entries). | Cap at 3–4 builds. Unit tests check complexity, benchmarks check absolute time (2026-12-17 rule). Run benches and human batches with builds paused. Re-run a flaky test once, then file it; never retry silently. |
| R4 | **Stage Manager, Spaces and full-screen hosts** made F029 and F065 manual checks inconclusive. | The pre-batch checklist (§4). F055 honest messages. Consider F105 if a slot is idle. |
| R5 | **Notarizing an embedded Python** (every nested Mach-O signed with hardened runtime and a secure timestamp; library validation; possibly an unsigned-executable-memory exception). | Prove F159 in self-signed mode early (W4). Do one notarization dry run as soon as the ID exists. Any entitlement exception needs an ADR (F158). notarytool ships with the Command Line Tools (we build without Xcode); if it's missing, Apple's Notary REST API is the documented fallback. |
| R6 | **Developer ID timing** gates the signed beta. | Config-switchable signing (F158). Everything else proceeds. L12 sets the fallback. |
| R7 | **TCC grants reset when the signing identity changes** (Accessibility is per host app; brief § 9). Testers would re-grant on every update. | Ship the beta with the final Developer ID identity. Never switch identity mid-beta. Onboarding detects and explains (F103). |
| R8 | **Replay brittleness.** Fingerprints include the frame bucket and window title, so a moved window or renamed document breaks a match. | Descriptor fallback only when the match is unique (F142). Per-step verification (F145). Model repair (F146). Timings show repairs honestly (F147). The demo uses `make demo` for a known state. |
| R9 | **Replay safety.** Stale targets, tampered skill files, cached consent. | Fresh observation per step. Gate and ticket on every step. Confirmations every time. Skill files are untrusted input (owned-file checks, strict schema). Red-team suite (F148). |
| R10 | **"No AI" claim** could be untrue when decisions are routed to a model. | F147 counts planner and decision calls per run. The README wording follows the measured default. |
| R11 | **AX-only scope** narrows which apps work. Non-English UIs confirm every press (F017; the localisation proposal is deferred). Secure Input ends Live. | Honest works/doesn't-work table (F168). README notes for non-English UIs and Secure Input. These are the first candidates for follow-up A. |
| R12 | **The spec contradicts the launch** (replay listed as a non-goal). | L1. A planner pass amends spec § 6 before F140's contract. |
| R13 | **Human bandwidth** is the bottleneck: four batches, a beta and the Developer ID. | Batches are prepared as checklists. Lanes keep building while a feature waits for its batch. |
| R14 | **Repo location.** iCloud-synced `~/Documents` hides `.pth` files and adds xattrs (F029 entry), which breaks `uv run hc` and codesign. | Move the repo out of iCloud before W4 (packaging), as the human already chose. |
| R15 | **Personal data and paths in history** before going public. | F174, and L13 for the human's decision. |

---

## 8. Planner proposals from progress.md

| Proposal | Decision |
|---|---|
| F036 arm/disarm direction + arm-refusal reply (F035 contract) | **In the slice:** F136, before F036. |
| Always-confirm class grant/authorize/run (F047 MEDIUM) | **In the slice:** F137. |
| Trusted action/why lines on the confirm card (F047) | **In the slice:** F138 (the why line may already exist from F044). |
| Decision-check calls in the F116 cost meter + span names in plan § 4.4 (F092, F098) | **In the slice:** F151. |
| "replay" action path (F048 contract) | **In the slice:** F144 fills the reserved `hc/session/replay.py`. |
| `untarget` message (F065 contract) | **Deferred.** It's needed when F123 multi-agent arrives, or when an Electron app joins the supported list. The 30 s idle lease is enough for one agent. |
| "Capability pending" hint / re-observe after 2.5 s for Electron `ax_partial` (F065 contract) | **Deferred** to follow-up A if the chosen app is Electron. |
| Audio wire path for brain-side STT (F095 contract) | **Deferred, post-launch.** v1.0 speech is on-device only; the README says cloud STT isn't wired in the app yet. |
| Release-only client after an abnormal exit (F033) | Deferred. |
| Localised intent keywords (F012) | Deferred; README note (R11). |
| SPEND stems and currency detection with Spends on (F040 security review) | **In the slice since 2026-12-20:** F188, before the built-in profile turns Spends on. |
| Span-only fence replacement (F015) | Deferred. |
| Schema `maxItems` and single-line `set` tightening (F003 security review) | Deferred to the next protocol bump after F136 (low risk; fold in if F136's bump makes it cheap). |
| Show labels and confirm file-sourced profiles with Sends/Spends on (F108) | Not reachable in v1.0 (no profile editor); stays on F109/F123. |
| `dev.handcuffs` placeholder bundle prefix (F018) | **In the slice:** F158. |
| "Live pre-act hardening" split from F036 (F036 sprint § 7.2) | **In the slice:** F179, after F036 and before F049 (F049 depends on it). |
| Typing a task in the menu bar has no owner (F101 contract § 9) | **In the slice:** F180, right after F101 and before F102/F157. |
| P1 scroll and pick executors (F049 contract § 12) | **In the slice:** F181 (scroll) and F182 (pick), client-act lane after F060, priority 2. |
| P2 Live confirm card in `hc run` (F049 contract § 12) | **In the slice:** F183, a minimal must-approve path pulled forward from F068 for the demo; F068 absorbs it. |
| P3 keystroke typing for fields AX can't set (F049 contract § 12) | **In the slice:** F184, after F060/F064/F062, with a security review. |
| Demo: a new voice/typed task replaces the running one (human, 2026-12-17) | **In the slice:** F185, after F180 and before F102. Open question L18. |

---

## 9. References (checked 2026-12-17)

- Apple, *Customizing the notarization workflow*: `notarytool submit --wait`, `store-credentials`, `stapler staple`. Disk images (UDIF) can be notarized and stapled; altool is no longer accepted. https://developer.apple.com/documentation/security/customizing-the-notarization-workflow
- Apple, *Hardened Runtime*: required for notarization; entitlements incl. `com.apple.security.device.audio-input`, `com.apple.security.cs.allow-unsigned-executable-memory`, `com.apple.security.cs.disable-library-validation`. https://developer.apple.com/documentation/security/hardened-runtime
- Apple, *Developer ID* (Developer ID Application certificate, notarization): https://developer.apple.com/developer-id/ · https://developer.apple.com/support/developer-id/
- Apple MetricKit `MXCrashDiagnostic` (macOS 12.0–27.3 per the page's availability): an optional source of our own crash stacks for F162. https://developer.apple.com/documentation/metrickit/mxcrashdiagnostic
- Apple Keychain `SecItemAdd` (plan § 14): https://developer.apple.com/documentation/security/secitemadd(_:_:)
- GitHub REST API, *Get the latest release* (`GET /repos/{owner}/{repo}/releases/latest`; latest = newest non-prerelease, non-draft): https://docs.github.com/en/rest/releases/releases
- GitHub, *Configuring issue templates* (issue forms in `.github/ISSUE_TEMPLATE/*.yml`, `config.yml`): https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/configuring-issue-templates-for-your-repository
- GitHub Discussions: https://docs.github.com/en/discussions
- python-build-standalone (latest release tag `20261215`; install-only archives; `aarch64-apple-darwin`): https://github.com/astral-sh/python-build-standalone/releases · https://docs.astral.sh/python-build-standalone/running/ (pending approval, L4)
- Contributor Covenant 3.0 (released 2025-07-28): https://www.contributor-covenant.org/
- Keep a Changelog 1.1.0: https://keepachangelog.com/en/1.1.0/

Re-check every version at build time, and pin the exact version in the feature's ADR (CLAUDE.md).


## Decisions recorded 2026-12-17 (evening)
- L18: Live survives a task replacement (F185); double-Esc and Stop still end Live.
- L19: the first demo runs typed in `hc run --live`; voice in the app follows after F102, F153 and F185.

## Decisions recorded 2026-12-21 (human; recorded by the planner)
- **Any app**: a task may open and switch to any app except the never-allowed ones, instead of being locked to the app that was in front when it started. Spec US-18, S-3, S-3a, S-4a, S-13, B-23; ADR 0061; F191 (app catalog), F192 (launch any app through the gate), F193 (the task follows the app). Placed on the wow path as b.2a, right after F188, risky lane. Instant "open <app>" stays in F091 (deferred); F091 is not split (its note says why). Answers the same day: L33 refuse look-alikes, L34 pin confusables (version follow-up open), L35 include ~/Applications, L36 no switch cap; L32 keeps the proposal.
- **Almost everything by voice** (verbatim: "handcuffs should be able to do almost everything, and the best part is doing it all by voice: opening and switching apps, writing inside them, clicking around, closing, opening, searching, playing music. Every app should be reachable apart from the ones we've already decided are never allowed."). Spec US-19; capability gap plan § 2.0 (b2); new F194–F198; F060, F181, F182 un-deferred (F184 conditional). The never list and one-tap classes are unchanged. Open: L37, L38, L39.

## Decisions recorded 2026-12-20 (human; recorded by the planner)
- **Wow features first**: new order § 2.0 (a) in-flight + batch L, (b) wow path, (c) installable; deferrals as listed there.
- **Public preview, no private beta**: F178's bar is (a)+(b)+(c) passing; F162–F164 deferred; L7, L12 obsolete.
- **Ship unsigned**: no Developer ID; F158 keeps the switch; the DMG is ad-hoc or self-signed; the README explains how to open it and the permission re-grant on updates (L27 corrects "right-click Open").
- **Smooth by default**: spec S-2, S-2a, S-3, S-4, S-4a, S-4b, S-5, S-6, US-6, US-8, B-22; ADR 0055; F187 (gate policy), F188 (Sends/Spends on, one tap), F189 (never ask twice), F190 ("did X" + Undo). L15 amended, L21 reversed. Sends: conflicting answers recorded as L22 (assumed one tap).
- **Process**: one contract round for features touching neither input nor the gate; security review unchanged; live checks batched (§ 6 rule 5).
- **Security review of the smooth-by-default spec (BLOCKED, 4 HIGH + 6 MEDIUM), fixes applied by the planner:** H1 unreadable facts are one tap (S-4, S-4a); H2 never-ask-twice carries over only after a pre-post client refusal (S-4b); H3 an approval matches only the agent's next app-touching action in the same pid, window and target (S-4b); H4 line breaks just run only in pinned editors and non-dev web text areas, and terminals, code editors and IDEs are high-risk (S-4, S-4a, L24, L30); M1 unplaced key combos tap as delete and unknown keys are denied (S-3, S-4); M2/M6 unreadable or unnamed controls in modals are grants in every language (S-4); M3 the send flip keeps money and modal Returns at one tap (S-4); M4 Live and the Undo button take only a real mouse-up in our panel, never persisted (S-6); M5 no input while push-to-talk or any user key is down, and push-to-talk pauses a running task (S-7, L26). ADR 0055 updated.

## Decisions recorded 2026-12-18
- L15 amended, "Search boxes aren't sends" (human, verbatim choice): Sends stays off by default. With Sends off, a plain Return is navigation, not a send, in either of two fields: a field macOS reports as a search field (role/subrole AXSearchField), or a known browser's address bar. It is allowed, and other rules still ask as today. Return in other fields (chat inputs, email bodies, forms, single-line fields not identified as search) is still a send and stays denied. Feature F186; spec S-2a; plan § 4.2. Open points: L20 and L21.
