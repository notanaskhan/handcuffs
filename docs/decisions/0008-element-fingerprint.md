# 0008 — Element fingerprint: canonical encoding, AX path, content rule

**Status:** accepted (F025 phase A, 2026-12-17)

**Context.** Every observed element carries a `fingerprint` (schema `^fp_[0-9a-f]{16}$`). The brain echoes it back with an action so the client can check that the target is still the element the planner saw. It must be stable across identical walks, change when the element is a different thing, never depend on what the user typed, and never carry a secret. Swift computes it today, and any later reimplementation must agree byte for byte.

**Decision.**
- **Format.** `fp_` followed by lowercase hex of the first 8 bytes of SHA-256 over the canonical bytes below. SHA-256 comes from CryptoKit `SHA256` (a system framework, macOS 10.15+, not deprecated): https://developer.apple.com/documentation/cryptokit/sha256 (checked 2026-12-17).
- **Canonical encoding.** Six UTF-8 fields, in this order, each preceded by its byte length as a 4-byte big-endian unsigned integer:
  1. the domain tag `hcfp1`;
  2. the role: the raw wire role (the one F024 sends; secure rows keep theirs, ADR 0006), or `?` when it is unknown or empty;
  3. the label, capped at 2,000 unicode scalars; empty when there is none (so none and `""` are the same);
  4. the frame bucket: `x,y,w,h` as base-10 integers, each `floor(v / 8)` of the **window-relative**, clamped frame; `-` when the row has no frame;
  5. the content (below), capped at 2,000 scalars; empty when there is none;
  6. the path: `role#index` steps joined by `/`, e.g. `AXGroup#0/AXButton#2`; empty for no steps.
  The length prefixes keep field boundaries unambiguous. Inside the path field a role containing `#` or `/` could alias another path; real AX roles are ASCII constants, and a collision only weakens an identity check that re-verify backs up (below).
- **Golden values** (pinned in `HCAccessFingerprintTests`, computed independently with Python `hashlib`):
  - `AXButton`, `Save`, frame (-1, 20, 80, 24) → bucket `-1,2,10,3`, no content, `AXGroup#0/AXButton#2` → `fp_577cc9bea7b8e671`;
  - `AXStaticText`, no label, no frame (`-`), content `Total: 42`, `AXGroup#1/AXStaticText#0` → `fp_ac755cbdf26b42a1`;
  - `AXCell`, no label, frame (0, 0, 0, 0), no content, `?#0` → `fp_888d8500f6c4d322`.
- **Buckets.** Floor division, so -1 → -1 and -8 → -1, -9 → -2. Frames are row origin minus window origin, clamped to ±1,000,000, so moving a window keeps every fingerprint. A move inside a bucket (100 → 102) keeps the fingerprint; a move across an edge changes it even by one point (103 → 104). That edge behaviour is accepted: see re-verify below.
- **AX path.** A list of `(normalized role, index)` steps from the window's **first child** down to the row.
  - The **window is excluded**: window z-order is not stable, and raising another window must not change anything.
  - The index counts siblings with the same normalized role among the children **the walker iterated at that level** (the filtered list after F023), including skipped, sealed, duplicate and unemitted structural nodes. Siblings whose role is unknown (the read failed, or they were skipped before any read) count under the sentinel role `?`.
  - So inserting a sibling with a different role, or a same-role sibling after the row, keeps the fingerprint; a same-role sibling inserted before it changes it. Distinct rows in one observation always differ, because twins with the same role, label and frame still have different path indexes.
  - Scrolling shifts indexes in a list. That's accepted, because the frame changes too.
- **Content rule** (staleness: a re-sorted list must not keep its old fingerprints).
  - **Editable or secure rows have no content input**, whatever else they hold, even when unlabelled. Typing never changes a fingerprint, and a secure value never enters it (the walker never reads one, ADR 0006).
  - Otherwise the content is the capped value when the row has one.
  - With no value and no label: an `AXRow` or `AXCell` takes its first child static text (gathered by the walker, capped), falling back to near text; any other row takes its near text.
  - A labelled row with no value has no content.
- **Not inputs:** value of editable or secure rows, flags (focus, selection and expansion change without the element changing), the window, the gen and the ref.
- **Re-verify tolerance.** The fingerprint is an exact identity token for the brain's echo, nothing more. For tolerance (a neighbouring bucket after a 1-point move, a scrolled list), the client keeps the current gen's rows as `ref → FingerprintInput`, and F037/F058 re-verify by comparing those fields with tolerance (bucket ±1, same role, label and path), not by hashing again. Later features build on this design.
- **Gen.** `GenCounter` (`Int64`, owned by HCClient): the first `next()` is 1 and each observation, reachable or not, adds exactly 1. It is a value type used only from the client's observation queue, so it is not thread-safe by design; overflow traps (unreachable in practice). Refs `e1…eN` are assigned in walk order within one gen.

- **Walker hook (phase B).** It adds no backend call and no new `.value` read site.
  - Each level counts every child it iterates (F023's visible list, fallback-filtered list or all children) by normalized role. A child counts under `?` if the walk never learned its role: it was a duplicate reference, setting its timeout failed, it hit the depth cap, its role read threw, or its role wasn't a string. A node with the placeholder role `AXUnknown` counts under `AXUnknown`.
  - `WalkRow.axPath` is that path, empty for a window row. `WalkRow.framePresent` is false when the frame was unreadable; the fingerprint then uses `-`.
  - `WalkRow.windowOrigin` is the root window's origin. It comes from the window's frame read (its row, or the viewport read at depth 0). When that frame is unreadable, the origin is unknown and frames are fingerprinted as they are (screen coordinates).
  - **Child text.** The contract says "first child static text". In tables an `AXRow` holds `AXCell`s that hold the text, so the walker takes the first non-secure `AXStaticText` row emitted **anywhere inside** the unlabelled, valueless row or cell (its value, else its label). That row's text already went through the single gated, capped read. If there is none, near text is the fallback.
  - `ObservationRows.elements(from:)` assigns refs `e1…eN` in walk order and fingerprints each row through `FingerprintInput(row:)`. Secure rows pass no value, near text or child text into it.
- **Several windows.** Paths start below each root window and frames are relative to it, so rows in two windows of the same app can share a fingerprint when they are identical in role, label, relative frame and path. An observation covers one target window, and refs stay unique, so this is accepted.

**Consequences.**
- Path indexes are asserted against the walker's iterated list in `HCAccessFingerprintTests` (unknown-role and duplicate siblings, off-screen insertion in the fallback list).
- Changing any field, its order, the tag, the bucket size or the path syntax is a format change: bump the tag (`hcfp2`) and the goldens together.
