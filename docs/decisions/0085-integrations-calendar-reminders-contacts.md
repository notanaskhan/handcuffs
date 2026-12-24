# 0085 — Integrations: calendar, reminders and contacts in the background

Status: accepted for the slice (builder, 2026-12-25; branch `integrations`, not merged, not run live). Builds on
docs/general-agent.md § 5 (integrations), § 2 (generality), § 7 (safety), § 9 (permissions when first needed),
ADR 0078 / 0079 (custom tools beside the toolset; the files tool's stat -> op binding), ADR 0084 (sends: never
ask setting). Protocol v1.22. **Needs a security review** (gate changes, new store access).

## Context

"Move my 3pm to 4pm", "what's on today", "remind me at 5" and "who is Sam" should just happen with no window
opening. macOS already offers the stores (EventKit for every synced calendar and reminders account, Contacts
for names); they need only a permission. The planner must ask for a capability, never a provider.

## Decisions

1. **Three custom tools, one interface per capability** (hc.providers.cu_tools, strict schemas, sorted by name in
   the request; hc.cu.integrations parses and bounds them):
   - `calendar`: `list {range: today | tomorrow | this_week, or start + end ≤ 31 days}` -> events (id, title,
     start, end, all day, location, calendar name, `has_attendees`, an https join link from the url, location or
     notes); `create {title, start, end ≤ 14 days, calendar?, location?, notes?}`; `move {event_id, start, end}`;
     `delete {event_id}` (one event, one occurrence of a repeating one, never the series, never bulk).
     `invitees` (non-empty) is refused before anything is posted with a fixed "needs the app" text: EventKit
     can't add invitees, so invites take the on-screen route (f-create-meeting).
   - `reminders`: `list {which: today | overdue | all, list?}`, `create {title, due?, list?}`, `complete {id}`.
   - `contacts`: `resolve {name}` -> up to 5 matches (name, ≤ 5 emails, ≤ 5 phones); read-only. More than one
     match: the answer tells the model to `ask_user` which one.
   Times are the Mac's local wall-clock minutes `YYYY-MM-DDTHH:MM` (real dates only). The prompt says to prefer
   these tools over clicking a calendar or reminders app and to answer questions from their results.
2. **Providers behind a seam.** Client `IntegrationStore` (HCClient/Integrations) with the real `EventKitStore`
   (EventKit + Contacts, compiled, never run in tests) and a test fake. `IntegrationTools` holds the logic:
   spans in local days, caps (50 events, 100 to-dos, 5 contacts), cleaned text (control / format / bidi
   characters dropped, 200 scalars), ids checked against the wire pattern, join-link extraction. Event ids are
   `eventIdentifier@occurrence-seconds` so one occurrence is found again; changes use `EKSpan.thisEvent`.
3. **Permissions when first needed** (general-agent § 9). The client reads `authorizationStatus` on every call
   and calls `requestFullAccessToEvents` / `requestFullAccessToReminders` / `CNContactStore.requestAccess` only
   when it is `notDetermined`; denied, restricted or write-only is `no_access` (the model is told to tell the
   user or use the app on screen). The latch, Live and the task fence are re-read after the prompt. The brain
   waits up to 60 s for an integration step's answer (the prompt), a stop still ends the wait at once. Usage
   strings: `NSCalendarsFullAccessUsageDescription`, `NSRemindersFullAccessUsageDescription`,
   `NSContactsUsageDescription` in app/Support/HCMenuBar-Info.plist (the responsible app's bundle).
4. **The gate** (runtime-only `Verb.INTEGRATION`; the Action's app is the front app, so a password manager,
   System Settings or handcuffs in front still denies; the wire app is `integration.<capability>` with no pid):
   - New policy kinds `calendar_read` (list, stat), `calendar_change` (create, move, delete), `reminders_read`,
     `reminders_change` (create, complete), `contacts_read`; an unknown operation reads as `calendar_change`.
     The ordinary row allows them all (reads and own changes just run, § 7); every element row is `na`; the
     password-manager, system-security and self rows deny (floor).
   - **An event change that notifies people is a send** (§ 7): a move or delete whose stat reported
     `has_attendees` is the `send_control` row (`always_confirm.send`), pinned as an ask floor
     (`ASK_FLOOR[send_control]` gains `calendar_change`). It follows the session's send setting: shipped
     `"ask"` shows the card; routing.toml `sends = "never_ask"` (ADR 0084) lets `PolicyStage(send_taps=False)`
     allow it with `note:always_confirm.send`, and the vision path then holds it 3 s ("Sending in 3s, say
     cancel"; the hold is element-less: nothing on screen is re-hit-tested, the client re-checks the facts).
     The label stage reads it as a send (Sends off denies). Any `attendees` value but a plain 0 reads as
     attendees (fail closed). A create carries no invitees (refused at parse), so it is ordinary.
   - **Effect from client facts, bound into the ticket** (ADR 0079's pattern): a move or delete first runs a
     read-only, gated, ticketed `stat` (`purpose` move | delete) that returns the event; the change's Action
     carries `attendees`, `was_start`, `was_end` (and the card summary built from them); the decision's digest
     binds them; hc.safety.integration_body rebuilds the wire args (`judged = {has_attendees, start, end}`) and
     mints a body only when the Action has exactly that shape; the client re-reads the event right before the
     change and refuses `stale` when any judged fact differs, `not_found` when it is gone.
   - Delete: one event per call (schema: one id; the 4th in a task asks, security pass), to the session's undo record (`Session.integration_undo`,
     newest 200: created / moved with the times before / deleted with the event as it was / completed).
     "Undo that" itself is not built.
   - Other stages: name floor exempt (no element), intent class navigate, step check skipped (no window).
5. **Privacy.** Titles, locations, notes, names, ids and times are the user's data: the dispatcher redacts the
   keys (`title, collection, location, notes, id, start, end, due, was_start, was_end`, plus `name`,
   `summary`); the model sees results only inside an `integration` fence; the Swift `InputResultBody` repr shows
   counts only; nothing is logged beyond counts.
6. **Protocol v1.22**: `input.member` `integration`, `input.args.integration`, `input_result.integration`,
   reason `no_access` (protocol/CHANGELOG.md; fixtures).

## Gate changes (explicit, for the security review)

- policy.toml: 5 new kinds (columns); `send_control` x `calendar_change` = ask; notes on the ordinary row;
  every other row x new kinds `na` (deny on the floor rows). docs/policy.md regenerated.
- hc.safety.policy: `Kind` gains the 5 kinds; `ASK_FLOOR[SEND_CONTROL]` gains `calendar_change`; `CU_KINDS`
  `<capability>.<op>` entries.
- hc.safety.policy_stage: integration steps always decided by the table; `integration_situations`;
  `PolicyStage(send_taps=)` allow-with-note when the only deciding rule is `always_confirm.send` and the session
  is "never_ask" (stages.default_stages passes the confirm rules' `send_taps`).
- hc.safety.cu_body: `VERB_OF integration`, body agreement (every other wire arg null), wire app;
  hc.safety.integration_body (new).
- hc.safety.label_stage: an attendee move / delete adds `sends`; hc.safety.name_floor EXEMPT; hc.safety.intent
  VERB_CLASS.
- hc.cu.send_hold.countdown `elementless` (integration steps): no re-hit-test after the hold.
- Client CuChecks: `integration` args only on that member, app `integration.<capability>`, pid null.

## Apple docs and SDK headers checked (2026-12-25, MacOSX27.3.sdk)

- EKEventStore `requestFullAccessToEvents(completion:)` / `requestFullAccessToReminders(completion:)` (macOS
  14+, EKEventStore.h; async forms used), `authorizationStatus(for:)` and `EKAuthorizationStatus.fullAccess /
  .writeOnly` (EKTypes.h, macOS 14+) —
  https://developer.apple.com/documentation/eventkit/ekeventstore/requestfullaccesstoevents(completion:),
  https://developer.apple.com/documentation/eventkit/ekeventstore/requestfullaccesstoreminders(completion:),
  https://developer.apple.com/documentation/eventkit/ekeventstore/authorizationstatus(for:)
- `predicateForEvents(withStart:end:calendars:)`, `events(matching:)`, `event(withIdentifier:)`,
  `save(_:span:commit:)`, `remove(_:span:commit:)`, `calendars(for:)`, `defaultCalendarForNewEvents`,
  `defaultCalendarForNewReminders()`, `fetchReminders(matching:completion:)`,
  `predicateForIncompleteReminders(withDueDateStarting:ending:calendars:)`, `save(_:commit:)` (reminder),
  `calendarItem(withIdentifier:)` — https://developer.apple.com/documentation/eventkit/ekeventstore
- EKEvent `eventIdentifier`, `occurrenceDate`, `isAllDay`, `startDate`, `endDate`; EKCalendarItem `title`,
  `location`, `notes`, `url`, `hasAttendees`, `calendar`, `hasRecurrenceRules`; EKReminder `dueDateComponents`,
  `isCompleted` — https://developer.apple.com/documentation/eventkit/ekevent,
  https://developer.apple.com/documentation/eventkit/ekcalendaritem/hasattendees
- Contacts: `CNContactStore.authorizationStatus(for:)` (`.limited` is iOS 18 only), `requestAccess(for:)`,
  `unifiedContacts(matching:keysToFetch:)`, `CNContact.predicateForContacts(matchingName:)`,
  `CNContactFormatter.descriptorForRequiredKeys(for:)` / `string(from:style:)` —
  https://developer.apple.com/documentation/contacts/cncontactstore
- Info.plist keys: https://developer.apple.com/documentation/bundleresources/information-property-list/nscalendarsfullaccessusagedescription,
  .../nsremindersfullaccessusagedescription, .../nscontactsusagedescription

## Security pass 2026-12-25 (fixed on this branch; no HIGHs)

1. **Late change after the first prompt:** `CuChecks.held(agent:seq:startedNs:)` answers `expired` once 55 s
   (`integrationWindowNs`) passed since the client began the step, so a change waiting behind the first macOS
   prompt never lands after the brain's 60 s wait ended (a retry would duplicate the event or to-do).
2. **Shared and delegated calendars:** an event whose organizer is someone else (`organizer != nil &&
   !organizer.isCurrentUser`) counts as notifying, like attendees (the send row). Gap: EventKit has no "this
   calendar is shared" fact, so a change to a shared calendar's own events (no attendees, the user as
   organizer) still reads as private; the other subscribers see it without a notification.
3. **Reminders:** create and complete refuse a list that doesn't allow changes (`off_limits`); `complete` goes
   through a stat like move / delete: the id and the to-do's list and due time are bound into the ticket
   (`judged.collection`, `judged.start`) and re-checked with the save.
4. **Delete cap:** the 4th and later integration delete in one task is the delete row (asks; pinned floor
   `ASK_FLOOR[delete_control]` gains `calendar_change`); the count rides the Action (`deletes`, never sent to
   the client); an unreadable count asks. Voice confirmation later.
5. **Text:** cards and answers never promise "it can be put back" (no undo replay exists yet); events carry
   `repeats` (`hasRecurrenceRules`), and a change to a repeating event says "this occurrence only".
6. **Store locking:** the list lookup in `reminders(list:)` runs under the store lock; move, delete and
   complete re-read the item, re-check the judged facts and save in one critical section (`still:` closure,
   `.stale`).
7. **Entitlements:** `com.apple.security.personal-information.calendars` and
   `com.apple.security.personal-information.addressbook` in app/Support/HCMenuBar.entitlements, and the same two
   keys for hc-client in app/Support/HCClient.entitlements (sign.sh signs the nested client with it and, in
   self-signed mode, checks its entitlements exactly). Resource access only; TCC still prompts. Reminders use
   the calendars key (no separate reminders entitlement exists in the hardened-runtime list): verify live.

Protocol (same minor 22, unmerged): `judged` gains `collection` and nullable `start` / `end`; events gain
`repeats`; a stat's `purpose` may be `complete`.

## Not done / needs a live check

- **Signing:** check on the VM that the self-signed app and hc-client (both with the two resource-access keys)
  get the Calendars, Reminders and Contacts prompts, and that reminders work with the calendars key alone.
- TCC attribution: the prompt should name handcuffs (the responsible app) with the usage strings above; check on
  the VM which bundle the grant lands on (app vs `dev.handcuffs.client`).
- Live (VM): permission prompt on first use (and the 60 s wait), list today / tomorrow / this week across an
  iCloud and a Google account, recurring-event occurrence move and delete, an attendee event's move (card with
  "ask"; hold then run with "never_ask"; does the server notify attendees?), all-day events, a read-only
  (subscribed) calendar refused, reminders due today / overdue, contacts with several matches -> ask_user.
- Scenarios: f-schedule-today, f-next-meeting, f-block-focus, f-move-meeting, f-free-slot, h-remind-* start in
  Finder and accept either route (end-state checks); new h-overdue-todos, f-move-meeting-attendees.
- MCP connectors and direct Google / Microsoft APIs (§ 5) are later providers behind the same tools.
