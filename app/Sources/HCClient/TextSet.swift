import Foundation
import HCAccess
import HCProtocol

/// chrome-typing (F059's client half): `set`, the planner's `put … replace`, for plain single-line fields
/// (`TextInsert.singleLineRoles`), and for an empty multi-line text field (a new note: nothing there to lose),
/// on the ladder's `Passed` target, which must be the judged focus. A multi-line field that holds text is
/// refused (`unsupported`): a whole-value replace there could drop rich text (spike finding 11). Bounded reads
/// → effect gate → range write (0, whole length) → re-read (that range, value unchanged) → effect gate → one
/// `kAXSelectedText` write → byte-exact read-back. Never a value write, never a retry. keystroke-typing (F184):
/// a text write read back unchanged, or a field whose `kAXSelectedText` isn't settable, gets the same text
/// typed over the selected value instead (`TextType`, its own per-key checks). Before this
/// the client answered every `set` with `failed/unsupported`, so typing into Chrome's address bar never ran.
///
/// The read-back is verified when the field holds exactly `text`, or `text` followed by a suffix that is the
/// field's whole selection: the app's own inline completion (Chrome's address bar suggests the rest of a URL
/// that way). The typed text is then in the field as written; the selected suggestion is what a person typing
/// the same text would see. Field text is never logged.
struct TextSet {
    typealias Outcome = ActExecutor.Outcome

    let executor: ActExecutor
    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    func run(_ text: String, _ passed: ActChecks.Passed) -> Outcome {
        // 1. Refusals with no effect: text roles only, the judged focus is the target, no empty text, no line
        //    break into a single-line field.
        guard let node = passed.target, passed.focus == node, passed.pid != nil,
            let role = passed.targetRole, ActChecks.textRoles.contains(role), !text.isEmpty
        else { return .failed(.unsupported) }
        let singleLine = TextInsert.singleLineRoles.contains(role)
        if singleLine, text.unicodeScalars.contains(where: TextInsert.lineBreaks.contains) {
            return .failed(.unsupported)
        }
        // 2. Bounded reads: value, selection, both attributes settable.
        let edit = world.edit
        guard let original = edit.value(node) else {
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        }
        if let refusal = checks.held(for: passed) { return .refused(refusal) }
        guard edit.selectedRange(node) != nil, edit.canSetSelectedRange(node) else {
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        }
        let canText = edit.canSetSelectedText(node)  // F184: not settable, the text is typed instead
        guard canText || TextType.chunks(text, role: role) != nil else {
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        }
        let units = Array(original.utf16)
        if !singleLine, !units.isEmpty { return .failed(.unsupported) }
        // Security pass LOW: a token field (Mail's To) holds its tokens as U+FFFC; never replace them wholesale.
        if units.contains(0xFFFC) { return .failed(.unsupported) }
        // 3. Effect gate, then select the whole value.
        if let refusal = effectGate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        switch edit.setSelectedRange(node, 0, units.count) {
        case .written: break
        case .timedOut: return .failed(.timeout)  // no text written; at most the selection moved
        case .failed: return .failed(.axError)
        }
        // 4. Re-read: the whole value is selected and unchanged.
        guard let reread = edit.selectedRange(node), let current = edit.value(node),
            UTF16Bytes.same(current, units)
        else { return checks.held(for: passed).map(Outcome.refused) ?? .failed(.stale) }
        if reread.location != 0 || reread.length != units.count { return .failed(.noEffect) }
        func typedInstead(_ fallback: Outcome) -> Outcome {
            let spot = TextType.Spot(before: units, location: 0, replaced: units.count, completes: true)
            return TextType(executor: executor).run(text, node: node, spot: spot, fallback: fallback, passed)
        }
        if !canText { return typedInstead(.failed(.unsupported)) }  // F184: no AX text write here
        // 5. Effect gate, then the one text write.
        if let refusal = effectGate(passed) { return .refused(refusal) }
        let write = edit.setSelectedText(node, text)
        let wrote = world.nowNs()
        // 6. Byte-exact read-back.
        let readBack = edit.value(node)
        let timing = (act: ActExecutor.micros(wrote - start), verify: ActExecutor.micros(since: wrote, world))
        func result(_ status: ActStatus, _ reason: ActReason?) -> Outcome {
            Outcome(status: status, reason: reason, actUs: timing.act, verifyUs: timing.verify)
        }
        guard let readBack else { return result(.unverifiable, nil) }
        let typed = Array(text.utf16)
        if UTF16Bytes.same(readBack, typed) { return result(.verified, nil) }
        if completes(readBack, typed, edit.selectedRange(node)) { return result(.verified, nil) }
        guard UTF16Bytes.same(readBack, units) else { return result(.failed, .mismatch) }
        switch write {
        case .written: return typedInstead(result(.failed, .noEffect))  // F184: the write was ignored
        case .failed: return typedInstead(result(.failed, .axError))
        case .timedOut: return result(.unverifiable, nil)  // a late write may still land
        }
    }

    /// The field holds `typed` and then a non-empty suffix that is exactly the selection: an inline completion.
    func completes(_ readBack: String, _ typed: [UInt16], _ selection: (location: Int, length: Int)?) -> Bool
    {
        let field = Array(readBack.utf16)
        guard let selection, field.count > typed.count, Array(field[..<typed.count]) == typed else {
            return false
        }
        return selection.location == typed.count && selection.length == field.count - typed.count
    }

    /// Latch, Live, the judged focus, Secure Event Input, then the sleep gap and expiry (`ActExecutor.gate`).
    private func effectGate(_ passed: ActChecks.Passed) -> ActReason? {
        if let refusal = checks.held(for: passed) { return refusal }
        if let refusal = executor.focusHolds(passed) { return refusal }
        if world.secureInputOn() { return .secureField }
        return executor.gate(passed)
    }
}
