# 0025 — Always-confirm class "grant" and the element `container`

**Status:** accepted (F137, 2026-12-17; contract docs/sprints/F137.md Rev 2)

**Context.**
- The F047 security review raised a MEDIUM, and F036 lists it as Live prerequisite (2): consent and execute
  buttons were plain-allowed under the run profile and under Sends-on Live. These are Allow, Authorize, Run,
  Install, Download, and OK / Continue / Open on a permission or download sheet. An injected page could get
  the agent to approve an OAuth or site-permission prompt, or to run a download.
- Spec S-4 did not list the class.
- "Open", "OK" and "Continue" are everywhere, so the brain has to know *where* a control is. Before this
  ADR the observation said nothing about sheets or dialogs.

**Decision.**
- **One rule id:** `always_confirm.grant`, returned with `confirm_must` by `AlwaysConfirmStage` through
  `hc.safety.grant.check`.
  - It reads the target itself and is independent of the classifier's single winning class.
    "Install and Send" is both send and grant.
  - It isn't an `IntentClass`. That keeps the label stage, the risk heuristics and the risk.v1 prompt
    unchanged.
  - It is in `ALWAYS_CONFIRM_RULES`, so it is also in `MUST_RULES`, and `tier_for` can never make it
    heads-up.
  - It is a must under all 16 label profiles: a grant is denied or must-asked, never allowed.
- **Words are hard-coded frozensets,** like the name floor. No data file can weaken them.
  - Grant words confirm anywhere: Allow, Authorize/Authorise, Grant, Approve, Trust, Accept, Agree, Run,
    Execute, Install, Download, Open Anyway, Proceed. The same set is listed in fr, de, es, pt, it and nl.
  - Context words confirm only in a modal or consent context: Open, OK, Okay, Continue, Yes, Enable,
    Connect, Pair, Add Extension, Add to Chrome, plus the same six languages.
  - Readings: the shared match form, the camelCase split, ASCII look-alikes (0→o, 1→l, |→l, I→l) and the
    whole-field skeleton. Matches are whole words plus listed run-on suffixes.
  - A field that is exactly a negation followed by one word is exempt ("Don't Allow").
- **Context: the element `container`.**
  - Every observed element carries a required `container: none|sheet|dialog|popover`. The client walk
    derives it from the role and subrole reads it already makes, so there is no new AX read; the call log
    is pinned.
    - `AXSheet` → sheet.
    - `AXPopover` → popover.
    - Web `AXApplicationDialog` / `AXApplicationAlertDialog` → dialog.
    - Any root that isn't an `AXWindow` with subrole exactly `AXStandardWindow` → dialog.
    - Otherwise the row inherits from its parent.
    - Constants checked against Apple's NSAccessibility.Role and NSAccessibility.Subrole reference on
      2026-12-17: https://developer.apple.com/documentation/appkit/nsaccessibility/role and
      https://developer.apple.com/documentation/appkit/nsaccessibility/subrole. None is deprecated. The two
      web subroles are engine strings that AppKit doesn't list.
  - In the brain, the resolver sets `TargetInfo.context`.
    - Only a `none` row on a page with a consent cue becomes `consent`. Example cues: "wants to access",
      "would like to access", and the same six languages.
    - The cue is scanned over every non-secure row of the table, trimmed rows included.
    - Consent never overrides a modal container.
- **Fail-closed rule: every resolver must set `TargetInfo.context`.** An unset context (`None`) or any
  string other than exactly `"none"` is treated as modal. A resolver that forgets it over-asks; it can
  never under-ask. The same goes for `grant_view()`: a resolver without it, or one that raises or answers
  anything but `False`, counts as showing a modal row.
- **`grant:unreadable`** catches foreign-language buttons in a modal context. It is scoped so it doesn't
  cause confirm fatigue:
  - only press-like roles (`AXButton`, `AXMenuButton`, `AXLink`, or no role);
  - only `tap`, space and put-as-press, never `pick`;
  - only the label's first 3 tokens are read, however long the label (security review MEDIUM);
  - only in a modal context, not consent.
- **Return** gets the grant id in two cases:
  - the view has any modal or consent row;
  - the focus is known and is itself in a modal or consent context, or names a grant.

  With an unknown or stale focus, only the view flag counts.
- **A `put` with a line break** into a modal or consent context gets the grant id: Return presses the
  sheet's default button.
- **Versioning.** `container` ships in protocol **v1.1 together with F136**, under lockstep versioning
  (ADR 0023). A required field with no minor bump of its own is fine under lockstep: the client and brain
  ship together from this repo, and no older peer exists. The CHANGELOG records it in the v1.1 section.

**Accepted false positives.**
- **"Open" in NSOpenPanel** asks (standalone and as a sheet). In a sandboxed app the Open panel is a
  powerbox file-access grant, so asking is defensible.
- **Long labels:** a context-free word anywhere in a label asks, e.g. "Learn how to allow pop-ups", "Run
  report", "Download PDF". The cost is one confirm. Being stricter is the safe direction.
- **An account row that is an `AXLink` or `AXButton` in a web dialog** ("Anas Khan" in an OAuth chooser)
  asks through `grant:unreadable`. Choosing an account there is part of a consent flow.
- **Any root window with a non-standard subrole** makes its OK, Open and Continue buttons ask.
  - The batched manual check records the root subrole of: NSOpenPanel (standalone and as a sheet), an
    Electron app (VS Code or Slack), a Catalyst app (Messages), a Chrome window, Chrome's permission bubble
    or Add-extension dialog, and a Preview Inspector panel.
  - **A main window that reports a non-standard subrole becomes a planner item before F036.**

**Browser security overrides** (security review LOW).
- "Visit this unsafe website/site" and "Keep anyway" ask anywhere.
- "unsafe" together with visit, continue, proceed, open, go or keep asks anywhere.
- "Visit this website" asks on a deceptive-site warning page. The consent cues include "deceptive website"
  and "unsafe website".

**Not grant words.**
- **"Block"** (coordinator decision): denying a permission fails safe, and blocking a contact belongs to a
  different class. F036 prerequisite (2) is closed by F137 with this documented exception.
- **"Next"** is ordinary navigation in any context. The final consent step uses a grant word or a context
  word.

**Residuals.**
- A full-page (non-modal) consent screen in a language other than English and the six listed, with every
  label on and an English `ui_language`. Inside a sheet, dialog or popover any language asks: the unreadable
  test reads the first 3 tokens of a button's label, however long the label is. The fix for full pages is
  F036 note (c): the client reports the app's language.
- A consent page whose wording misses every cue phrase keeps its "Continue" or "OK" plain while labels
  allow it. "Allow", "Accept", "Authorize" and the like still ask anywhere.
- There is no end-of-word matching ("Rerun", "Reinstall"). A label split across two named controls ("Al" +
  "low") isn't joined; such a control is the page's own button, not a real grant prompt.
- System permission UIs (TCC, Gatekeeper, SecurityAgent, CoreServicesUIAgent, System Settings) stay
  hard-denied (`deny.system_security`). This class covers in-app and in-browser prompts.

**Consequences.** Grants ask on every action path (planner, instant commands, replays, MCP) through the one
gate. Consent is never stored: replays ask every time. The confirm card's trusted why-line reads "grants
access or runs something (always_confirm.grant)".

## Update 2026-12-22 (music-fixes, human decision): structure, not vocabulary
Live: "click Start Listening" in Music asked as a grant (`grant:unreadable`: "listening" isn't in the English
UI list). Music's main window probes (read-only, 2026-12-22) as `AXWindow` / `AXStandardWindow` with SwiftUI
hosting views, so the walk already reports `none` there; the ask came from a modal context (most likely
Music's welcome sheet) plus the word list. The human chose structure over growing word lists:
1. A normal window (`none`) just clicks, any words, any language (unchanged).
2. An unknown context is a normal window. Client: a root window is a dialog only for subrole `AXDialog` /
   `AXSystemDialog` (sheets, popovers and web dialogs as before); standard, floating, unknown, missing or
   unreadable subroles are `none`. Brain: `TargetInfo.context` None or any unexpected value is a normal window.
   Every control of a system prompt process (`grant.SYSTEM_PROMPT_APPS`: SecurityAgent,
   UserNotificationCenter, CoreServicesUIAgent, coreautha, ...) is modal whatever the walk read.
3. In a real dialog GRANT_WORDS and CONTEXT_WORDS still ask, and `grant:unnamed` still asks. An unreadable
   label alone (`grant.model_decides`) goes to the decisions model (grant.v1, `hc.safety.grant_model`): only
   `no` lets it click; `yes`, `unsure`, a timeout, a malformed answer, an error, no decisions route, or an app
   out of scope asks (`grant:model_yes` / `grant:model_none`). No word list was added.
