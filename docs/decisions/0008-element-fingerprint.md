# 0008 — Element fingerprint: canonical encoding, AX path, window, content rule

**Status:** accepted (F025, 2026-12-17; format `hcfp2` after the security review and evaluator review). The "Re-verify tolerance" paragraph is superseded by ADR 0038 (re-verify is exact and unique).

**Context.** Every observed element carries a `fingerprint` (schema `^fp_[0-9a-f]{16}$`). The brain echoes it back with an action so the client can check that the target is still the element the planner saw. It must:
- stay the same across identical walks;
- change when the element is a different thing;
- never depend on what the user typed;
- never carry a secret.

Swift computes it today, and any later reimplementation must agree byte for byte.

**Decision.**
- **Format.** `fp_` followed by the lowercase hex of the first 8 bytes of SHA-256 over the canonical bytes below. SHA-256 comes from CryptoKit `SHA256` (a system framework, macOS 10.15+, not deprecated): https://developer.apple.com/documentation/cryptokit/sha256 (checked 2026-12-17).
- **Text normalization.** "Capped" means the first 2,000 unicode scalars, with nothing else changed (no trimming, no case or Unicode normalization at this stage). The walker has already trimmed labels before this.
- **Role normalization.** A role is `?` when it was never learned (nil) or is literally `?`. Any other role (including `""`) is kept if it matches `^[A-Za-z]{1,64}$` (ASCII letters, counted in unicode scalars) and becomes `AXUnknown` otherwise. This is the wire role F024 sends (secure rows keep their raw role, ADR 0006). Normalization is applied to the row's role and to every path step, in `AXPathStep.init`, `FingerprintInput.init` and again in `Fingerprint.canonical`, so no caller (replay, MCP) can put `#` or `/` into a path and alias another path.
- **Canonical encoding.** Seven fields, in this order. Each is encoded as UTF-8 and preceded by its UTF-8 byte length as a 4-byte big-endian unsigned integer:
  1. the domain tag `hcfp2`;
  2. the window: the root window's title, capped; empty when it has none;
  3. the role, normalized as above;
  4. the label, capped; empty when there is none (so none and `""` are the same);
  5. the frame bucket: `x,y,w,h` as base-10 integers (a leading `-` for negatives, no spaces), each `floor(v / 8)` of the **window-relative**, clamped frame; `-` when the row has no frame;
  6. the content (below), capped; empty when there is none;
  7. the path: `role#index` steps joined by `/` (index in base 10), e.g. `AXGroup#0/AXButton#2`; empty when there are no steps.

  The length prefixes keep field boundaries unambiguous, and normalized roles contain no `#` or `/`.
- **Golden values** (pinned in `HCAccessFingerprintTests`, computed independently with Python `hashlib` over this encoding):

  | Window | Role | Label | Frame (bucket) | Content | Path | Fingerprint |
  |---|---|---|---|---|---|---|
  | `Untitled` | `AXButton` | `Save` | (-1, 20, 80, 24) → `-1,2,10,3` | none | `AXGroup#0/AXButton#2` | `fp_df9225ca842889c6` |
  | none | `AXStaticText` | none | none → `-` | `Total: 42` | `AXGroup#1/AXStaticText#0` | `fp_81f47f774d479bdd` |
  | `Inbox – Mail` (U+2013) | `AXCell` | none | (0, 0, 0, 0) → `0,0,0,0` | none | `?#0` | `fp_ab226eb2a8660082` |
- **Buckets.** Floor division, so -1 → -1, -8 → -1 and -9 → -2. Frames are the row origin minus the window origin, clamped to ±1,000,000, so moving a window keeps every fingerprint. A move inside a bucket (100 → 102) keeps the fingerprint; a move across an edge changes it, even by one point (103 → 104). That edge behaviour is accepted (see re-verify below).
- **Window discriminator.**
  - `Walker.walk` visits **every** root window of the app, so one observation can hold rows from several windows. Two windows with the same layout (two Mail drafts) would otherwise give identical fingerprints. The window title tells them apart without depending on z-order: raising a window changes nothing.
  - The title is the window row's own label (title > description > help), from reads the walk already makes; no new read is added. `AXIdentifier` is not used: it isn't in the walk's closed attribute set, and reading it would be a new read.
  - **A title change changes every fingerprint in that window** (a document rename, an unread count in a title). That is fail-safe: the old fingerprints look stale, and the target is re-observed rather than acted on.
  - **Residual:** two windows with the **identical** title and layout still give identical fingerprints (they differ only in ref). An echoed fingerprint can't tell them apart, so F049/F058 must refuse a target whose fingerprint appears more than once in the observation. A test pins this.
- **AX path.** A list of `(normalized role, index)` steps from the window's **first child** down to the row.
  - The **window is excluded**: window z-order is not stable. The window title (above) stands in for it.
  - The index counts siblings with the same normalized role among the children **the walker iterated at that level**: F023's visible list, its fallback-filtered list, or all children. Skipped, sealed, duplicate and unemitted structural nodes all count.
  - A sibling counts under `?` when the walk never learned its role: it was a duplicate reference, setting its timeout failed, it hit the depth cap, its role read threw, or its role wasn't a string. A role read as the empty string counts under `AXUnknown`, the same role its row carries.
  - `AXPathCounter` is the single helper behind both `AXPathStep.step(at:among:)` and the walker.
  - So inserting a sibling with a different role, or a same-role sibling after the row, keeps the fingerprint; a same-role sibling inserted before it changes it. Within one window, distinct rows always differ: twins with the same role, label and frame still have different path indexes.
  - Scrolling shifts indexes in a list. That's accepted, because the frame changes too.
- **Content rule** (staleness: a re-sorted list must not keep its old fingerprints).
  - **Editable or secure rows have no content input**, whatever else they hold, even when unlabelled. Typing never changes a fingerprint, and a secure value never enters it (the walker never reads one, ADR 0006).
  - Otherwise the content is the capped value when the row has one.
  - With no value and no label: an `AXRow` or `AXCell` takes its child text (below), falling back to near text; any other row takes its near text.
  - A labelled row with no value has no content.
- **Not inputs:**
  - the value of editable or secure rows;
  - flags (focus, selection and expansion change without the element changing);
  - window z-order and window position;
  - the gen and the ref.
- **Re-verify tolerance.** *Superseded by ADR 0038: re-verify is exact and unique (no ±1 bucket tolerance); a changed fingerprint is `stale` and the run re-plans.* The fingerprint is an exact identity token for the brain's echo, nothing more. For tolerance (a neighbouring bucket after a 1-point move, a scrolled list), the client keeps the current gen's rows as `ref → FingerprintInput`. F037/F058 re-verify by comparing those fields with tolerance (bucket ±1, same window, role, label and path), not by hashing again. Later features build on this design.
- **Gen.** `GenCounter` (`Int64`, owned by HCClient): the first `next()` is 1, and each observation, reachable or not, adds exactly 1. It is a value type used only from the client's observation queue, so it is not thread-safe by design. Overflow traps, which is unreachable in practice. Refs `e1…eN` are assigned in walk order within one gen.
- **Walker hook.** It adds no backend call and no new `.value` read site.
  - `WalkRow.axPath` is the path above, empty for a window row.
  - `WalkRow.framePresent` is false when the frame was unreadable; the fingerprint then uses `-`.
  - `WalkRow.windowOrigin` comes from the window's own frame read (its row, or the viewport read at depth 0). When that frame is unreadable, frames are fingerprinted in screen coordinates.
  - `WalkRow.windowTitle` is the window row's label.
  - **Child text.** The contract says "first child static text". In tables an `AXRow` holds `AXCell`s that hold the text, so the walker takes the first non-secure `AXStaticText` row emitted **anywhere inside** the unlabelled, valueless row or cell (its value, else its label). That text already went through the single gated, capped read.
  - `ObservationRows.elements(from:)` assigns refs `e1…eN` in walk order and fingerprints each row through `FingerprintInput(row:)`. Secure rows pass no value, near text or child text into it.

**Consequences.**
- `HCAccessFingerprintTests` asserts path indexes against the walker's iterated list (unknown-role, empty-role and duplicate siblings, off-screen insertion in the fallback list). It also checks that same-layout windows with different titles give unique fingerprints, and pins the identical-title residual.
- Changing any field, its order, the tag, the bucket size, the normalization or the path syntax is a format change: bump the tag (`hcfp3`) and update the goldens together.
