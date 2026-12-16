# 0006 — Secure fields keep their label; never a value, near text or `editable`

**Status:** accepted (F024, 2026-12-16)

**Context.** F022 reads a node's role and subrole first and seals secure subtrees, but its security review left one question open: title, description and help are read on secure fields too, so should secure rows keep that label? The planner has to know a password field exists ("type the password into the Password field" needs a target), but nothing typed into one may ever leave the client.

**Decision.**
- A secure row (role or subrole exactly `AXSecureTextField`, or a role/subrole read that failed or wasn't a string) **keeps its label** (title > description > help, e.g. "Password").
- It **never** carries a value, never receives near text, never offers near text to later rows, and never gets `editable`. Its subtree is never walked.
- One guard, `SecureGuard.mayRequestValue(role:subrole:roleError:subroleError:)`, takes the raw read results and is the only gate in front of a `.value` request. A source-scan test pins that single call site.
- On the wire the element keeps its **raw role** with `secure: true`. It is never rewritten to `AXSecureTextField`, so F025 fingerprints the same role that goes on the wire. `ObservationRows.element` forces `value`, `near` and `editable` off whenever `secure` is set, whatever the row holds. The brain renders every secure row as `secure (redacted)` with only its frame, so the label is visible to the client and the wire but not to the planner prompt today.
- Role matching is exact. Case or whitespace variants aren't treated as secure, but they aren't value-carrying roles either, so their value is never read.

**Why the label is acceptable.** A label is static UI text the app shows everyone, not what the user typed. In a web area it can be an author-controlled `aria-label`, so it's untrusted data like any other screen text (escaped and fenced by the renderer, F013/F014). It is never a secret.

**Consequences.**
- If the renderer later shows secure labels to the planner, it can do so without touching the client, since the wire already carries them.
- A field the app doesn't mark as secure (a custom control that draws its own dots) isn't covered. That's an app bug outside what AX can tell us, and it's out of scope for F024.
