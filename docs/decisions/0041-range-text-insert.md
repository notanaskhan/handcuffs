# 0041 — Range text insert: set the insertion point, write the selected text, read back byte-exact

**Status:** accepted for the build (F058, 2026-12-18). Contract: docs/sprints/F058.md with Rev 2 (approved),
plus one LOW. Evaluator approval and security review of the build are still pending. Supersedes ADR 0033's
"Typing (Slice 1)" rule for `insert`.

## Context

Spike findings 11 and 16: setting `kAXValue` replaced the whole Notes value and dropped its title line and
formatting. Setting `kAXSelectedTextRange` to the insertion point and then `kAXSelectedText` kept both. F049
Slice 1 only inserted at an empty selection and checked the read-back loosely (the value grew and contains
the text). F058 adds `at end` and `at start`, moves all three modes onto one path, and makes every verdict
exact.

## Decisions

### One path for end, start and selection (`HCClient/TextInsert.swift`)

1. **Refusals, with no effect** (`failed/unsupported`):
   - the target's role isn't a text role (`AXTextField`, `AXTextArea`, `AXSearchField`, `AXComboBox`), or
     the target isn't the judged focus;
   - the text is empty;
   - a line break (`\n`, `\r`, U+2028, U+2029) goes into a single-line role;
   - the value can't be read, or is longer than 20,000 UTF-16 units;
   - there is no selected range, or the range or the selected text isn't settable;
   - the range lies outside the value;
   - `at selection` over a non-empty selection;
   - an `at selection` caret between the two halves of a surrogate pair.
2. **Plan.** The insertion point is:
   - `end`: the value length in UTF-16 units;
   - `start`: 0;
   - `selection`: the caret.

   `expected` is a `[UInt16]` splice. The `InsertPlan` (agent, action id, pid, bundle id, fingerprint,
   location, length 0, old text `""`, new text) is handed to `ActExecutor.onPlan` before the first write.
3. **Effect gate**, then the range write `(location, 0)`.
4. **Re-read.**
   - The range must read `(location, 0)` and the value must be byte-exact unchanged.
   - The value changed, a non-empty selection appeared, or either read failed or timed out: `failed/stale`.
   - The range write was ignored (the caret is elsewhere, the value unchanged): `failed/no_effect`.
   - In both cases no text is written and `act_us` is `null`.
5. **Effect gate** again, then exactly one `kAXSelectedText` write. Nothing is ever retried.
6. **Byte-exact read-back** (`Array(a.utf16) == b`; Swift `String ==` would equate é and e + U+0301):

   | Read-back | `.written` | `.failed` | `.timedOut` |
   |---|---|---|---|
   | `expected` | verified | verified | verified |
   | unchanged | `failed/no_effect` | `failed/ax_error` | unverifiable |
   | other | `failed/mismatch` | `failed/mismatch` | `failed/mismatch` |
   | unreadable | unverifiable | unverifiable | unverifiable |

   A range write that errors answers `failed/ax_error` or `failed/timeout` with no text write.
7. **Restore** (`end`/`start` only, after `verified`). If the user had a selection elsewhere, it is put back,
   shifted by the inserted length when it began at or after the insertion point. It is skipped unless all of
   these hold:
   - latch, Live, focus, Secure Event Input and expiry are all fine;
   - the caret is still right after the insert;
   - the value is still byte-exact `expected`.

   A skip or a failed restore never changes `verified`. It logs `insert.restore_skipped <action_id> <cause>`
   with a fixed cause code and no text.

**The effect gate** is: latch, Live, the judged focus (same element, same owner pid), Secure Event Input,
then `ActExecutor.gate` (sleep gap, ticket expiry).

**Timeouts.** Every AX call uses the wiring's per-element messaging timeout (150 ms) on the element it is
made on, never the system-wide element.

### Wire (protocol v1.6)

`failure_reason` gains `mismatch` and `stale`. F184's keystroke fallback keys only on `failed/no_effect`
with `act_us` set, i.e. a text write that read back unchanged. The step-4 `no_effect` wrote no text, so
it never triggers F184. `readback` stays `null`.

### Outcomes for retry owners (F061/F067)

- **Guarantee no text change** (at most the caret moved): every `refused/*`, `failed/unsupported`,
  `failed/stale`, and the step-4 `failed/no_effect` (`act_us` null). Also the range write's `failed/ax_error`
  or `failed/timeout`, which carry no `act_us`.
- **May have changed the value** (re-observe before anything else): `verified`, `unverifiable`,
  `failed/mismatch`, the step-6 `failed/no_effect`, and the step-6 `failed/ax_error`. The last two read back
  unchanged, but a late write can't be excluded.

### Undo gap

- **No journal until F062.** F058 writes none (F062 depends on F058). B-12 isn't met, so **F062 blocks any
  user-facing build that enables Live inserts**. Until then Live insert runs only in batch B against
  FixtureApp and `handcuffs-*` targets.
- **What F062 must do.** It journals the `InsertPlan` at `onPlan`, before the range write. F063's undo must
  read back the range before restoring, because the plan records `oldText: ""`.
- **Superseded in part by ADR 0048 (F062).** The journal lives in the brain, recorded before the act is
  written; the client reports only the proven range (`act_result.range`). `onPlan` stays a test seam.

## Residuals (for the security review)

- **The step 4 → 6 race.** Between the re-read and the text write (about two IPC round trips plus the second
  effect gate), the user could select text, and the write would replace it. That loss can't be undone until
  F062.
- **Same-string ambiguity.** Inserting `"a"` at the end of `"aa"` and writing it anywhere else both give
  `"aaa"`, so a whole-value compare can't tell where a run of repeated text landed. The insertion point is
  set and read back at step 4, so this needs an app that ignores a range it just reported.
- **Time budget.** The worst case inside the executor before the text write is 12 AX calls × 150 ms, about
  1.8 s, against the 2 s ticket TTL:
  - 4 planning reads;
  - 2 focus reads at gate 1;
  - the range write;
  - 2 re-reads;
  - 2 focus reads at gate 2;
  - the text write.

  A hung app therefore usually ends at gate 2 as `refused/expired`, with no text written.
- **The value bound.** Documents over 20,000 UTF-16 units are refused (planner proposal P2: a bounded
  `kAXStringForRangeParameterizedAttribute` read-back).

## Sources checked (2026-12-18; macOS SDK 27.3 headers on this machine and the developer documentation)

- **`kAXSelectedTextRangeAttribute`.** Header: "The range of characters (not bytes) that defines the current
  selection of an editable text element. Value: An AXValueRef of type kAXValueCFRange. Writable? Yes."
  (`HIServices/AXAttributeConstants.h`). Docs: macOS 10.2+, not deprecated.
  https://developer.apple.com/documentation/applicationservices/kaxselectedtextrangeattribute
- **`kAXSelectedTextAttribute`.** The header says "Writable? No", but AppKit exposes
  `NSAccessibilityProtocols.h` `@property (nullable, copy) NSString *accessibilitySelectedText` (macOS
  10.10+) read-write, and NSTextView implements it. Whether it can be set therefore varies by app, so
  `AXUIElementIsAttributeSettable` and the read-back are mandatory. Docs: macOS 10.2+, not deprecated.
  https://developer.apple.com/documentation/applicationservices/kaxselectedtextattribute
- **`AXValueCreate(_:_:) -> AXValue?`**: "Encodes a structure pointed to by valuePtr into a CFTypeRef";
  `kAXValueTypeCFRange = 4` (`AXValue.h`). Docs: macOS 10.2+, not deprecated.
  https://developer.apple.com/documentation/applicationservices/1459351-axvaluecreate
- **`AXUIElementSetMessagingTimeout`**, per element: it "sets it only for that object, not for other
  accessibility objects that are equal to it" (`AXUIElement.h`, macOS 10.4+).
  https://developer.apple.com/documentation/applicationservices/axuielement_h

No new dependency: ApplicationServices is a system framework.
