# 0006 — Secure fields keep their label; never a value, near text or `editable`

**Status:** accepted (F024, 2026-12-16)

**Context.** F022 reads a node's role and subrole first and seals secure subtrees, but its security review left one question open: title, description and help are read on secure fields too, so should secure rows keep that label? The planner has to know a password field exists ("type the password into the Password field" needs a target), but nothing typed into one may ever leave the client.

**Decision.**
- A secure row (role or subrole `AXSecureTextField`, or a subrole read that failed or wasn't a string) **keeps its label** (title > description > help, e.g. "Password").
- It **never** carries a value, never receives near text, never offers near text to later rows, and never gets `editable`. Its subtree is never walked.
- One guard, `SecureGuard.mayRequestValue(role:subrole:roleError:subroleError:)`, takes the raw read results and is the only gate in front of a `.value` request. A source-scan test pins that single call site.
- On the wire the element keeps its **raw role** with `secure: true`. It is never rewritten to `AXSecureTextField`, so F025 fingerprints the same role that goes on the wire. `ObservationRows.element` forces `value`, `near` and `editable` off whenever `secure` is set, whatever the row holds. The brain renders every secure row as `secure (redacted)` with only its frame, so the label is visible to the client and the wire but not to the planner prompt today.
- Matching fails closed on variants (security review and re-check), for role and subrole alike. The text is folded (case-, width- and diacritic-insensitive, no locale), everything except ASCII letters is dropped, and the rest is compared to `axsecuretextfield`. So `AXTextField` with subrole `axsecuretextfield`, ` AXSecureTextField`, `AXSecureTextField\n`, inner ZWSP/ZWJ/soft hyphen/space/NUL, a trailing U+FE0F, fullwidth letters, combining accents or `İ` (U+0130) is secure. Punctuated forms such as `AX-Secure-TextField` also count as secure, which is the closed side. Near-misses with extra letters (`AXSecureTextFieldX`) stay not secure.
- **Residual:** cross-script homoglyphs (e.g. Cyrillic `е` U+0435 for Latin `e`) don't fold to ASCII. They're dropped, which leaves a near-miss that is not secure. Real AX roles and subroles are ASCII constants set by the toolkit, so this would take a deliberately hostile app.
- A node whose role read throws, is `.missing` or isn't a string gets no row and its subtree is sealed: no child attribute is read.

**Why the label is acceptable.** A native label is static UI text the app shows everyone, not what the user typed. In a web area, `aria-label`/`title` on a secure field are author-controlled: they are untrusted data like any other screen text (escaped and fenced by the renderer, F013/F014), and a hostile or buggy page **may mirror the field's contents** into them. The brain renders secure rows without their label today.

**Consequences.**
- The wire already carries secure labels, but showing them to the planner, or in traces, logs or debug dumps, is a separate change that **needs its own security review** (because of the mirroring risk above).
- A field the app doesn't mark as secure (a custom control that draws its own dots) isn't covered. That's an app bug outside what AX can tell us, and it's out of scope for F024.
