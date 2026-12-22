# 0061 — Any app: a task may open and switch to any app except the never-allowed ones

**Status:** decided by the human on 2026-12-21 (relayed by the coordinator); recorded by the planner the same
day. The details below are the planner's proposal and become accepted when F191–F193 are built and
evaluated. The human answered the open points the same day (`docs/launch.md` § 0): L33 refuse look-alikes;
L34 pin the confusables data; L35 include ~/Applications; L36 no switch cap. L32 was not asked, so the
planner's proposal stands. Still open: the L34 version follow-up and L39 (web-app shortcut signatures).
Renumbered from 0059 by the coordinator (0059 is F063's undo ADR, 0060 is F067's).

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
   catalog holds the regular running apps plus the apps installed under four roots: /Applications,
   /System/Applications, /System/Library/CoreServices and the current user's ~/Applications (L35, human:
   including Chrome's web-app shortcuts). Each root is read one nested level deep (e.g. Utilities,
   Chrome Apps.localized), with real app bundles only and no symlinks. LaunchTrust gains ~/Applications
   under the same rules, with its Apple-anchored signature requirement unchanged. The client builds the
   catalog on request (F191). **One symlink is allowed (L40, human 2026-12-21): Apple's Safari-style
   cryptex link.** A top-level entry in /Applications/ that is a symlink owned by root, whose fully resolved
   path is /System/Volumes/Preboot/Cryptexes/App/System/Applications/<X>.app (same <X>, depth 0), counts.
   That cryptex directory is a resolved-only fifth root, in the catalog and in LaunchTrust's location rule;
   it is never accepted as a path reached any other way. The signature rule is unchanged; every other
   symlink is still refused. The never list is unchanged:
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
   app claim flow as before. Every later action runs the full gate. There is no cap on moves per task
   (L36, human). Stop, Live end, task replacement, claims and F068's step cap bound a runaway. Claims die
   with the task.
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
- Stop, Rehearsal, claims, Private mode and the step cap (F068) all still apply. There is no separate
  switch cap.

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
4. **~/Applications is user-writable.** Any process running as the user can drop an app there. Such an
   app opens only if it is properly signed (Apple-anchored, which includes Developer ID). An ad-hoc-signed
   drop is listed but refused at launch. If Chrome's web-app shortcuts turn out to be ad-hoc signed, they
   are refused the same way (L39).
5. **The app list is personal data.** It stays on the Mac, inside the brain's memory, and is never sent to
   a model or logged (F191 canary test).
6. **Basic signature validation in a user-writable folder.** LaunchTrust checks with
   `kSecCSBasicValidateOnly`, which does not validate every sealed resource. In ~/Applications (user-writable)
   a process running as the user could alter a properly signed bundle's resources and it would still pass.
   It needs local code execution as the user already, and the executable's own signature is still checked.
   Recorded for the security review; a full validation there is a possible later hardening (cost measured
   in F192).
7. **LaunchServices picks the copy.** `NSWorkspace.urlForApplication(withBundleIdentifier:)` may return a
   copy outside the trusted roots (e.g. in ~/Downloads) even when a trusted copy exists. LaunchTrust then
   refuses (fails closed), so "open X" fails although X is installed. F192/F193: report this as "can't open
   that copy", not as "not installed"; trying the catalog's trusted path instead is a later option.
8. **Intended narrowing (F191).** An app deeper than one nested folder below a root, or reached through any
   symlink other than Apple's cryptex link (e.g. a symlinked `Xcode.app`), is no longer listed or opened.

## Consequences

- F191 (catalog, protocol minor bump), F192 (gate), F193 (session and prompt). Each is risky-lane work:
  one contract round, full evaluation, security review (workflow "Launch speed mode").
- `deny.not_allowed` keeps its id, but for `launch` it now means "not in the catalog". New deny ids:
  `launch.ambiguous`, `launch.unknown`, `launch.lookalike`. These are rule ids in the decision record, not
  user-tunable rules.
- **Confusables data (L34, approved by the human 2026-12-21).** Unicode's `confusables.txt` is pinned as
  package data. It is never fetched at runtime, and a test and the loader check it against this record:
  - **Version:** the human approved "17.0.0", which was the planner's stale figure. The current release,
    checked 2026-12-21, is UTS #39 **18.0.0** (document dated 2026-08-27; data dated 2026-09-01). The
    planner proposes pinning 18.0.0 unless the human says 17.0.0 (L34 follow-up).
  - **Source:** https://www.unicode.org/Public/18.0.0/security/confusables.txt (about 745 KB). 17.0.0 is
    at https://www.unicode.org/Public/17.0.0/security/confusables.txt (dated 2025-08-15, about 728 KB).
    Since 17.0, the security data lives in the versioned `Public/<version>/security/` directories.
  - **Licence:** the Unicode terms of use, https://www.unicode.org/terms_of_use.html.
  - **Pinned (F192, 2026-12-21): 18.0.0.** Downloaded once by hand on 2026-12-21; it is byte-identical to
    https://www.unicode.org/Public/security/latest/confusables.txt that day (18.0.0 is the latest release).
    763,128 bytes, header `# Version: 18.0.0` (line 8; `# Date: 2026-08-06`), 6,712 data lines, every one
    of type `MA`, closing `# total: 6712`.
  - **SHA-256:** `6ed3ee967c9dfdf6677d563c9985182fbc50a2efb7d6059cd57b2e2ce18f5b92` (also in
    `brain/hc/safety/unicode/confusables.pin.toml` and `hc.safety.confusables.SHA256`).
  - **Licence (shipped):** Unicode License v3, https://www.unicode.org/license.txt, copied to
    `brain/hc/safety/unicode/LICENSE-UNICODE.txt`.
  - **Unicode version gap:** the data is Unicode 18.0.0; Python 3.14.11's `unicodedata` is 16.0.0. The 125
    mapped code points Python can't see are `Cn` to it, so a name holding one is refused (planner name:
    hidden; catalog name: None, reachable by bundle id only). The gap fails closed.
- F141's recorder should record launch steps so that "again" replays the switch through the gate.
- README (F169) states the residuals above.

## Implementation notes (F191, built 2026-12-21)

- **One location rule** (`AppLocation`, shared by the catalog and `LaunchTrust.trustedPath`): `<root><X>.app`
  or `<root><F>/<X>.app`, no `..`/`.`/empty or hidden component, `<F>` not an `.app`; deeper is refused
  (`/Applications/A/B/X.app`, `Xcode.app/Contents/Applications/…`). `trustedURL` compares the unresolved path
  with its `realpath` (no symlink anywhere) and passes the home from `getpwuid(getuid())`, never `$HOME`.
  The cryptex link is the only exception (decision 1). Residual 8 is the intended narrowing that follows.
- **Not `Bundle(url:)`**: Apple's docs say it returns the existing cached `Bundle` for a URL, so an app
  updated in place would keep a stale identifier for the client's life. The catalog reads
  `Contents/Info.plist` itself (`O_NOFOLLOW`, regular file, ≤ 1 MiB, `PropertyListSerialization`) and checks
  `Contents/MacOS/<CFBundleExecutable>` with `lstat`.
- **Bounded listing**: a lazy `FileManager.enumerator` (`.skipsSubdirectoryDescendants`) read up to 4,096
  entries per folder and 20,000 per listing; hitting a bound sets `truncated`.
- **Running apps**: kernel pids (`proc_listallpids`, ADR 0049), then a new `NSRunningApplication` per pid for
  the activation policy, bundle id and name; `NSWorkspace.runningApplications` is not used.
- **Names** are scrubbed in the brain (control, format, bidi, unassigned, separators, Unicode 16.0.0
  `Default_Ignorable_Code_Point` pinned in `hc.core.ignorable`, Hangul fillers and U+2800): the entry stays,
  reachable by bundle id only. Names never reach a log, a span, a prompt or the app channel.

## Implementation notes (F192, built 2026-12-21)

- **One resolver** (`hc.safety.launch_resolve.resolve`), reached only through `hard_deny.launch_target` /
  `launch_resolution`: hidden characters, pinned never-names, never bundle ids, look-alikes, then the union
  of the exact tiers (folded bundle id, name, last component), never candidates, the well-known binding,
  then unknown / ambiguous / one; a truncated catalog resolves a name only through a unique bundle-id hit.
  The resolved id keeps its exact case; every rule comparison folds it (risk, hard-deny's second check).
- **Pinned names** (`safety/rules/launch.toml`): never-names and each well-known name bound to its bundle
  ids. "Google Chrome" is bound to Google's four channel ids (`com.google.Chrome`, `.beta`, `.dev`,
  `.canary`), so two real Chrome channels both named "Google Chrome" are a question, not a look-alike.
- **Code-signing identifiers are exact strings.** Apple's *Code Signing Requirement Language*: "The
  expression `identifier =` constant succeeds if the unique identifier string embedded in the code signature
  is exactly equal to constant." So the act carries the catalog's exact id (the card shows it folded, for
  its lowercase pattern only).
- **A launch ends the task** (D9): one fixed line, the count of queued lines it dropped, exit 0; a declined
  launch card never re-plans.
- **Residual 9 (F192 Rev 1 R13; F191 security review LOW 2): LaunchTrust pins no team.** Its requirement is
  `identifier "<id>" and anchor apple generic`, and Apple's doc says `anchor apple generic` accepts "code
  signed by Apple, including code signed using a signing certificate issued by Apple to other developers",
  while `anchor apple` is "Apple's own code, signed by Apple". So a notarized Developer ID impostor in
  ~/Applications that signs as `com.google.Chrome` would pass. Not changed in F192 (no Swift change in this
  feature); proposed for the backlog: `anchor apple` for `com.apple.*` ids, and the team id or the
  designated requirement of the resolved catalog entry for the rest.

## F193 notes (contract Rev 1, 2026-12-21)

- **Bring-forward: one per app per task** (coordinator decision on the F193 contract's R3). F053's "one
  bring-forward per task" becomes one per app per task: each app the task moves to gets its own single
  bring-forward (so a moved-to Chrome that Stage Manager keeps off stage is brought forward once). Returning
  to an app already brought forward in this task grants no second one; its off-stage view gets the reach
  line. The set dies with the task. This amends ADR 0037's per-task rule for moves only.
- **Bounce pause** (human 2026-12-21, with L36's no switch cap): moving between the same apps 3 or more
  times with no other verified step pauses and asks (F193 D4a, why `switching`).
- **Where the one resolved app's name or bundle id appears** (amends F191 D15, which allowed names in no
  log, span or model request): the planner NOTEs `now in <name> (<bundle id>)` / `already in …` (name
  escaped, capped at 64) and `<bundle id> did not open (…); still in <bundle id>` (ids only); the SCREEN
  header (unchanged); stdout fixed lines and the run tag `[agent · app]` (incl. the F061 summary line); the
  app channel's `state working AppInfo(bundle id, name)`; app progress records (bundle id only); the
  `retarget` timing span (bundle ids only, never a name). Nowhere else, and never another catalog entry.
  Every bundle id is checked against the bundle-id pattern before it is written to any of these.

## Implementation notes (F193, built 2026-12-22; merged without deep review, human 2026-12-22)
- Decision 5 as built: `hc.session.retarget` (`decide`, `move`, `arrived`, `bounces`, `not_opened`). The move
  claims the new app **before** it ends the hold and releases the old claim (plan.md § 5.6 step 3 reordered),
  so a claim conflict changes nothing. A stop is checked after each step; `Session.retarget_to` is the only
  writer of `Session.target` after `__init__` and sets `allowed_apps` to the new app only.
- The sent act's bundle id must equal `Dispatched.launch_bundle_id` (the gate's resolved id, set from the same
  `launch_target` call as the dispatcher's record); nothing is re-resolved after the gate.
- Every claim the task took is kept in `Session.claimed` and released at task end, stop, replacement and Live
  end (`release_claims`, never `release_agent`).
- Q1 answered (no switch cap): moves don't count toward `MAX_PLANNER_TURNS`; bouncing between the same apps 3
  or more times with no other verified step pauses with why `switching`.
- A cold launch settles: up to 10 read-only re-observes 200 ms apart while the new app is `off_space` or
  `not_running`. The bring-forward allowance is one per app per task (`FocusState.tried_apps`).
- Timing span `retarget` (`app`, typed `from_app`, never a name). The planner prompt's first line and launch
  line changed (no personality, no app list).

## References (checked 2026-12-21)

- Apple, `FileManager.enumerator(at:includingPropertiesForKeys:options:errorHandler:)` (macOS 10.6+):
  https://developer.apple.com/documentation/foundation/filemanager/enumerator(at:includingpropertieskeys:options:errorhandler:)
- Apple, `URLResourceKey.isSymbolicLinkKey` (macOS 10.6+):
  https://developer.apple.com/documentation/foundation/urlresourcekey/issymboliclinkkey
- Apple, `Bundle.init(url:)` (macOS 10.6+; returns the existing object for a URL):
  https://developer.apple.com/documentation/foundation/bundle/init(url:)-a2t0
- Apple, `PropertyListSerialization.propertyList(from:options:format:)` (macOS 10.6+):
  https://developer.apple.com/documentation/foundation/propertylistserialization/propertylist(from:options:format:)
- Apple, `NSRunningApplication.init(processIdentifier:)` and `activationPolicy` (macOS 10.6+):
  https://developer.apple.com/documentation/appkit/nsrunningapplication/init(processidentifier:) ·
  https://developer.apple.com/documentation/appkit/nsrunningapplication/activationpolicy
- Unicode 16.0.0 `DerivedCoreProperties.txt` (`Default_Ignorable_Code_Point`):
  https://www.unicode.org/Public/16.0.0/ucd/DerivedCoreProperties.txt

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
- Apple, *Code Signing Requirement Language* (`identifier` is exact equality; `anchor apple` vs
  `anchor apple generic`):
  https://developer.apple.com/library/archive/documentation/Security/Conceptual/CodeSigningGuide/RequirementLang/RequirementLang.html
- Unicode License v3: https://www.unicode.org/license.txt
- Unicode Technical Standard #39, *Unicode Security Mechanisms*, version 18.0.0 (2026-08-27): confusable
  skeletons and `confusables.txt`: https://www.unicode.org/reports/tr39/ · data
  https://www.unicode.org/Public/18.0.0/security/ · latest https://www.unicode.org/Public/security/latest/
- Chromium app shims (web-app shortcuts in `~/Applications/Chrome Apps.localized/`) and their code-signature
  handling: https://chromium.googlesource.com/chromium/src/+/HEAD/chrome/browser/apps/app_shim/code_signature_mac.cc
