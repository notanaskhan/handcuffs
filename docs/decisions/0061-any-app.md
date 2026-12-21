# 0061 — Any app: a task may open and switch to any app except the never-allowed ones

**Status:** decided by the human on 2026-12-21 (relayed by the coordinator); recorded by the planner the same
day. The details below are the planner's proposal and become accepted when F191–F193 are built and
evaluated. Open points L32–L36 (`docs/launch.md` § 0) can change details; until they are answered, the
assumptions below hold.

Amends: spec S-3 (what "the allowed list" means), S-4a ("opening allowed apps"), S-13 (note); adds US-18,
S-3a, B-23. Relates to ADR 0033 (launch trust and `activates = false`), ADR 0037 (bring-forward hold),
ADR 0051 (task replacement) and ADR 0055 (smooth by default).

## Context

Each session builds its gate context with the task's one target as the only allowed app
(`brain/hc/session/session.py`: `allowed_apps=(target,)`). `launch_target` (`brain/hc/safety/hard_deny.py`)
therefore resolves a `launch` name only against that one app. Live on 2026-12-21, "open google chrome" from
FixtureApp was refused `deny.not_allowed` (`launch-not-allowed`). The wow path ("search Chrome for flights
to Goa", launch.md § 1) needs a task that starts in one app to open and continue in another.

The brain doesn't know which apps are installed. The only name table is `hc/core/data/known_apps.json`,
which has 10 entries. The client already checks every launch (F049, `LaunchTrust`): the app must be under
/Applications, /System/Applications or /System/Library/CoreServices, have a valid Apple-anchored
signature, and is opened with `activates = false`.

## Decision

1. **The allowed list is every app in the task's app catalog that isn't never-allowed** (spec S-3a). The
   catalog holds the regular running apps plus the apps installed under the three launch-trusted roots
   (one nested level, e.g. Utilities). The client builds it on request (F191). The never list is unchanged:
   `deny.self` and `deny.system_security` (System Settings, Passwords, Keychain Access, security agents).
2. **Resolution is exact** (F192): bundle id, app name (NFKC + casefold) or last bundle-id component.
   There is no substring or fuzzy tier for `launch`. F028's substring tier stays for the user's own
   `--app`. One bundle: just runs. Several: `launch.ambiguous`, and the user gets a question built from
   the catalog. None: `launch.unknown`. The dispatcher sends exactly the resolved bundle id, as today.
3. **Look-alike names are refused** (`launch.lookalike`, L33). A name whose confusable skeleton
   (UTS #39) equals another catalog name's or a pinned well-known name's, but isn't the same name after
   NFKC + casefold, is denied, even when an installed app has exactly that name.
4. **High-risk apps still get one tap** (`risk.high_risk_app`, ADR 0055): opening one, and every action in
   it.
5. **The task follows the app** (F193, spec B-23). After a verified launch, or a launch of an already
   running app in Rehearsal, the session claims the new app before it releases the old one. It also ends
   the old bring-forward hold, drops the old table, ends the turn and observes the new app. Agent id and
   app claim flow as before. Every later action runs the full gate. A task may move at most 5 times (L36).
   Claims die with the task.
6. **Private mode is the exception**: no catalog is requested or listed, a launch resolves only to the
   private app, and the target never moves.
7. **The planner prompt** says that `launch` opens an app or switches to an open one and ends the turn.
   The system prompt stays one fixed constant, with no persona and no app list. The catalog never
   reaches any model.
8. **Instant "open <app>"** stays in F091 (deferred). When it's built, it must produce the same launch
   action and go through F192/F193.

## Why this shape

- **Gate first, data second.** The gate decides on a bundle id from a catalog snapshot, and the client
  re-checks location and signature for that bundle id at launch. A display name never decides what runs.
- **No fuzzy matching.** Partial matches are how a hostile page's "Chrome Helper" or a look-alike app
  would slip in. The exact last-component tier covers "chrome" for com.google.Chrome without that risk.
- **Claim before release.** No moment exists in which the agent holds no app while a turn is in flight,
  and no moment in which a second agent could take the new app between the gate and the move.

## What still protects the user

- Never rules are unchanged and keep their rule ids. Hostile pages that say "open System Settings" or
  "open Passwords" are denied with no card (F192 red-team rows).
- Terminals, code editors and the other high-risk apps take one tap, with the trusted action line
  `launch <bundle id>` (F138).
- The client opens only trusted locations with Apple-anchored signatures, never activates the app itself,
  and refuses a bundle id that differs from the ticket.
- Stop, Rehearsal, claims, Private mode and the step and switch caps all still apply.

## Newly exposed (accepted residual, for the README)

1. **An injected instruction can open an ordinary app and keep working there with no card**, for example
   opening Mail and drafting text. This extends ADR 0055 residual 1 from "other allowed apps" to "any app
   that isn't never-allowed or high-risk". One-tap classes (send, pay, delete, grant) still tap in every
   app.
2. **Opening an app has side effects of its own**: login items, update checks, a restored window. The
   agent can't undo that. The "did X" line (F190) names the app that was opened.
3. **Any signed app in the trusted roots counts**, including one an attacker managed to install there
   under its own Developer ID with an ordinary-looking name and its own bundle id. Exact-name ambiguity
   and the look-alike rule cover name tricks, not a distinct app the user really has installed.
4. **The app list is personal data.** It stays on the Mac, inside the brain's memory, and is never sent to
   a model or logged (F191 canary test).

## Consequences

- F191 (catalog, protocol minor bump), F192 (gate), F193 (session and prompt). Each is risky-lane work:
  one contract round, full evaluation, security review (workflow "Launch speed mode").
- `deny.not_allowed` keeps its id, but for `launch` it now means "not in the catalog". New deny ids:
  `launch.ambiguous`, `launch.unknown`, `launch.lookalike`. These are rule ids in the decision record, not
  user-tunable rules.
- The look-alike check needs Unicode's confusables data (UTS #39, version 17.0.0, 2025-09-04) pinned as
  package data. That is new third-party data and needs the human's approval (L34). Fallback without it:
  a name holding any non-ASCII letter after NFKC resolves only by exact bundle id.
- F141's recorder should record launch steps so that "again" replays the switch through the gate.
- README (F169) states the residuals above.

## References (checked 2026-12-21)

- Apple, `NSWorkspace.OpenConfiguration.activates` (macOS 10.15+; default `true`, brings the app to the
  foreground): https://developer.apple.com/documentation/appkit/nsworkspace/openconfiguration/activates
- Apple, `FileManager.contentsOfDirectory(at:includingPropertiesForKeys:options:)` (macOS 10.6+; a
  shallow search):
  https://developer.apple.com/documentation/foundation/filemanager/contentsofdirectory(at:includingpropertiesforkeys:options:)
- Apple, `FileManager.displayName(atPath:)` (macOS 10.0+; the localized display name):
  https://developer.apple.com/documentation/foundation/filemanager/displayname(atpath:)
- Apple, `Bundle.bundleIdentifier` (macOS 10.0+; `CFBundleIdentifier`):
  https://developer.apple.com/documentation/foundation/bundle/bundleidentifier
- Apple, `NSRunningApplication.localizedName` (macOS 10.6+):
  https://developer.apple.com/documentation/appkit/nsrunningapplication/localizedname
- Apple, `NSWorkspace.runningApplications` (macOS 10.6+; updates only while the main run loop runs in a
  common mode; KVO recommended):
  https://developer.apple.com/documentation/appkit/nsworkspace/runningapplications
- Unicode Technical Standard #39, *Unicode Security Mechanisms*, version 17.0.0 (2025-09-04): confusable
  skeletons and `confusables.txt`: https://www.unicode.org/reports/tr39/
