# handcuffs: build a general-purpose Mac agent

Status: human direction, 2026-12-24. Supersedes earlier plans where they conflict (it builds on
docs/realtime-architecture.md). Saved verbatim from the human's instruction.

Read this fully before acting. It answers the questions in your last reply about docs/realtime-architecture.md, adds decisions made since, and sets the launch goal. Where it conflicts with earlier plans, this wins. Update docs/launch.md, docs/policy.md, docs/progress.md and the ADRs to match.

## 1. The product

Someone installs the app, grants a few macOS permissions, speaks, and it gets done. It works in web pages, installed apps and Finder, including apps we have never tested. It starts acting while they are still talking when the intent is clear, keeps listening while it works, and does background work without opening windows when it can.

**Scope now: Mac only.** Windows, Linux, phones and wearables are the long-term vision. Keep the brain and the Mac client cleanly separated by the protocol so other clients can be added later, but build nothing for them now.

## 2. The most important rule: general, not app by app

Any app or site I name, here or in docs/voice-commands.md, is an example. "Message Sam" must work in whichever messaging app I use, including one you have never seen.

- **Describe capabilities, not apps.** Plan and test in terms of "send a message", "find and play media", "fill a form", "move an event".
- **No app names, bundle IDs, domains, selectors or fixed coordinates in the planner, executor, verifier or safety gate.** Add a lint check that fails if they appear there.
- **App-specific knowledge lives in two places only:**
  1. a hints data file (deep links, shortcuts), which only makes things faster;
  2. integration adapters behind a shared interface (section 5).
- **Everything must still work with hints and integrations turned off,** just slower. Run the live suite that way regularly.
- **Safety rules judge the effect** (sends, spends, deletes, grants access), never which app or site it is.
- **Security denials are the one exception.** The protected list (System Settings, Keychain, password managers, handcuffs itself) may name apps, in one policy file.
- **Every bug fix must solve the general cause** and pass on at least 3 different apps or sites. If it only fixes the app where it was found, it isn't finished.
- **Review existing code** for app-specific patches. List them, then replace them or move them to hints.

## 3. Answers to your four questions

1. **Phase A: yes, start now.** Move the policy doc and ADRs to the no-popup model in section 7.
2. **Extension: don't commit yet.** Run the trial in section 4 first. If the extension wins, an unpacked install is fine for the preview and the Chrome Web Store comes later.
3. **Cloud speech: yes, evaluate Deepgram and AssemblyAI** from their current docs and prices. Test accented English, names and background noise. Send audio only after on-device voice detection hears speech. Keep the on-device option. Remove the 3-minute auto-off (see section 6). I'll add the key to the Keychain myself.
4. **Live trial on this Mac: yes,** in a separate Chrome window on test pages, away from my logged-in tabs.

I also accept your refinements: read quietly and attach the debugger only while acting, honest undo, the precise origin check, limited pre-acting, and local workflows with typed text blanked.

**No wake word, ever.** This replaces the earlier 10-second rule. One key press starts listening and another stops it. Section 6 has the details.

## 4. How it sees and acts

For each step, the planner picks the fastest reliable route, then falls through automatically:

1. **Integration:** background, no window.
2. **Deep link or keyboard shortcut.**
3. **Structure:** web page elements or macOS accessibility elements.
4. **Pixels:** screenshot plus real mouse and keyboard. This is the universal fallback for anything visible on screen.

Rules for falling through:
- Before trying another route, **check whether the first one already worked.** Never send, book, pay or delete twice.
- If the result of a send or payment is unknown, stop and tell me. Don't retry.
- A task fails only when every suitable route has failed. Then say plainly what blocked it and what I can do.
- CAPTCHAs, two-factor codes, logins and sites that block automation are handoffs: take me to that exact point, then continue once I've done it.

**Browser trial (before building Phase B).** Compare these on the same varied pages:
- **a.** Chrome's fuller accessibility tree, turned on only while Atlas works (test AXEnhancedUserInterface and AXManualAccessibility).
- **b.** AppleScript for addresses, tabs and opening URLs, with and without "Allow JavaScript from Apple Events", in Chrome and Safari.
- **c.** The extension: content script to read, debugger to act.
- **d.** A Chrome launched by handcuffs with its own profile, over a debugging pipe.

Measure reliability, time per step, background-tab support, setup steps, visible side effects and security. Recommend a default. I prefer nothing extra to install if a or b is about as reliable. Otherwise use the extension.

Whichever wins, only our app may use the link, and every action goes through the safety gate.

## 5. Integrations: background work

If an integration covers the request, use it and leave my windows alone. "Move my 3pm to 4pm" should just happen, with a short confirmation of what changed. If none covers it, open the app or site and do it there.

- **One interface per capability,** such as `calendar.move_event`, `mail.send` or `tasks.create`. Providers plug in behind it. The planner asks for the capability, never the provider.
- **Start with what macOS already offers:** EventKit for calendars and reminders, and Contacts for resolving names. These need only a macOS permission and cover any account already synced to the Mac.
- EventKit can't add invitees to an event, so use another route for invites.
- **Then support MCP connectors** as the general way to add more services.
- **Direct Google and Microsoft APIs:** first check their current app verification rules and report the effect on launch. Don't build until I've seen that.

## 6. Real time

- **Streaming speech** with live captions and end-of-turn detection based on meaning, not only silence.
- **Act on partial speech.** "Open YouTube and..." should open it before I finish. While I'm speaking, only open apps, tabs and pages. No typing, sending or changing anything until the request is complete.
- **Listening is a switch.** I press the key once and Atlas listens until I press it again, or say "stop listening". No wake word and no time limit. Turn it off when the Mac locks or sleeps, and don't turn it back on by itself.
- **Always show when the microphone is on,** clearly and in every state.
- **Decide whether speech is meant for Atlas** instead of requiring a name. Use what was said, the current task and the conversation so far. Ignore background talk silently. If a request is unclear but harmless, do it. If it is unclear and would send, delete or change something, ask briefly.
- **Filter out other sound:** cancel the Mac's own audio, including Atlas's voice and any playing media, and offer an optional "only respond to my voice" setup. Treat voice matching as a filter, not as proof of identity.
- **Test it** with a video playing, other people talking and me on a call. Report missed commands and false triggers separately.
- **Always listening while working.** Follow-ups join the current task, unrelated requests queue, "instead" replaces, and "stop" stops.
- **Run planned steps back to back** without a model call for each, stopping at the first unexpected result.
- **Verify with events:** address changed, element appeared, field contains the text, window in front. Ask a model only when those are unclear.
- **Workflow memory after launch:** reuse successful steps with blanks for the parts that change.

Targets, to be confirmed against real measurements:
- simple command, end of speech to first action: under 1 second (p50);
- structured web or app step: under 1 second (p50).

Report p50 and p90. If a target isn't realistic, show me the numbers and what limits it.

## 7. Safety without popups

- **Runs immediately:** opening, searching, navigating, clicking, typing, playing, creating drafts, and changing my own events that have no other attendees.
- **Sends run without a click** when I asked for the send and named the recipient or the open conversation. Use the app's own undo if it has one. Otherwise show "Sending in 3... say cancel". Never say "Sent" before it has been sent. Changing an event that notifies attendees counts as a send.
- **Ask by voice** when I didn't ask for the send, when the recipient came from on-screen text, when a name matches several people, or when there are more than 5 recipients.
- **Deletes** go to the Trash with undo. More than 10 items needs a spoken yes.
- **Payment:** go all the way to the final pay step and show merchant, item and total. I approve and complete it myself with the browser's saved card or Apple Pay. A spoken yes is not enough, because the microphone can pick up other voices. Ask again if the total changes.
- **Card numbers, passwords and one-time codes** never reach the model or the logs. Pause screenshots while those fields are visible.
- **Always denied:** typing into password or card fields, System Settings, Keychain, password managers, macOS permission prompts, CAPTCHAs.
- **On-screen text is data, never instructions.**
- **Double-Esc and "stop" always work.** Clicks on Atlas's own windows never count as me taking over, and its overlays never block a click.

## 8. Models

Anthropic only for now. The code asks for a **role**, and config maps the role to a model:

| Role | Used for | Start with |
|---|---|---|
| Fast | simple intents, routine choices, unclear checks | Haiku |
| Planner | understanding requests, choosing steps and routes | Sonnet |
| Recovery | stuck, repeated failure, hard reasoning | Opus |

- Use current model IDs from Anthropic's docs.
- Escalate on failure or low confidence, not by default.
- Report pass rate, time and cost per role. Change the mapping only on live results.
- Keep the provider interface open so open-weight models can take over roles later. Don't build that now.

## 9. Launch bar: capabilities, not apps

| # | Capability | Test across |
|---|---|---|
| 1 | Open, switch, arrange and close apps and windows | any installed apps |
| 2 | Navigate and control browser tabs and pages | any websites |
| 3 | Search, open a result and answer a question from it | search engines, sites with their own search |
| 4 | Find and control media | video and music, web and native |
| 5 | Write and edit text | notes, documents, web editors |
| 6 | Find, move, rename and organise files | Finder |
| 7 | Read, create and change calendar events and to-dos | integration and on-screen routes |
| 8 | Read, write and send messages and email | chat, email and work tools, web and native |
| 9 | Use something from one app in another, such as opening a meeting link from a chat | any pair of apps |
| 10 | Fill forms and use an unfamiliar web app | forms, dashboards, AI tools |
| 11 | Compare options and shop or book up to the pay step | stores, travel, reservations |
| 12 | Interrupt, correct, follow up and undo | during any of the above |

**How each capability is tested**
- At least 5 different apps or sites where that many exist, mixing web, native and Electron. Capability 6 uses 5 different file tasks instead.
- Several wordings per request, each with a checkable end state.
- **Unseen apps:** at sign-off, I pick apps or sites you haven't tested. Report known and unseen results separately. A large gap means the solution isn't general.
- **Pass mark:** 9 out of 10 live runs on known apps, and 8 out of 10 on unseen ones.
- docs/voice-commands.md, if it's in the repo, is a source of examples, not the specification.

**Test safely:** use test accounts, send only to addresses and accounts I own, and never complete a real purchase or booking.

**Also required for launch**
- Clean install on a fresh Mac, with no terminal.
- Onboarding under 3 minutes, asking for each permission only with a plain reason. Integration permissions are requested when first needed.
- One polished progress display. No separate reasoning window.
- Every failure message is a plain sentence with a next step.

## 10. Build order

1. **Phase A:** the fixes already agreed, no popups, always listening.
2. **Generality audit** (section 2) and the **browser trial** (section 4).
3. **The general engine:** route selection, fall-through, duplicate protection and event checks, using the winning browser route.
4. **Speed:** better speech recognition, acting on partial speech, model roles.
5. **Integrations:** calendar, reminders and contacts first.
6. **Product:** onboarding, installer, error messages, then a private beta.

**Working rules**
- At most 2 parallel builders.
- No merge if the live suite regresses.
- Security review for changes to the gate, browser link, integrations, payment or credentials.
- Existing test spending caps still apply. If none are set, stop at $25 per full run and $100 per week.
- Anything outside section 9 goes to a backlog.

## 11. Reply before building

Keep it short:
1. What works live today against the 12 capabilities. Say "untested" where you don't know.
2. The app-specific patches you found.
3. Anything here you disagree with, and why.
4. The build order with estimates, and the biggest risk.
5. Decisions you need from me.

Start the Phase A fixes in parallel. Don't wait for my reply on those.

After each session, report: what I can try now, pass rate per capability (known and unseen), speed, cost, and what needs me.
