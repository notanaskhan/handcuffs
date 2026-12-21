import Foundation
import HCAccess
import HCProtocol

/// F063 (docs/sprints/F063.md § 2, Rev 2 V7–V10; ADR 0059): `replace_range`, the undo's restore, on the ladder's
/// `Passed` target only (the judged focus, `ActChecks` row 16). It writes only if the field's UTF-16 units at
/// `[location, location + length)` are exactly `expect`'s (else `refused/stale`, nothing written), then:
/// effect gate → range write (location, length) → re-read (the selection is exactly that range and the value
/// unchanged) → effect gate → one `kAXSelectedText` write of `text` → byte-exact read-back. The user's selection
/// is put back afterwards (shifted on success) behind the effect gate. Never keys, never a value write, never a
/// retry, never the insert plan seam. `act_us` is set iff the text write was attempted (V7). Field text is never logged.
struct TextRestore {
    typealias Outcome = ActExecutor.Outcome

    let executor: ActExecutor
    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    func run(_ text: String, location: Int, length: Int, expect: String, _ passed: ActChecks.Passed)
        -> Outcome
    {
        // 1. Refusals with no effect.
        guard let node = passed.target, passed.focus == node, passed.pid != nil,
            let role = passed.targetRole, ActChecks.textRoles.contains(role)
        else { return .failed(.unsupported) }
        let expected = Array(expect.utf16)
        guard location >= 0, length >= 1, expected.count == length else { return .failed(.unsupported) }
        if TextInsert.singleLineRoles.contains(role),
            text.unicodeScalars.contains(where: TextInsert.lineBreaks.contains)
        {
            return .failed(.unsupported)
        }
        // 2. Bounded reads.
        let edit = world.edit
        guard let original = edit.value(node) else {
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        }
        if let refusal = checks.held(for: passed) { return .refused(refusal) }
        guard let selection = edit.selectedRange(node), edit.canSetSelectedRange(node),
            edit.canSetSelectedText(node)
        else { return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported) }
        let units = Array(original.utf16)
        // No addition, so a hostile offset can't overflow and trap.
        guard location <= units.count, length <= units.count - location,
            !TextInsert.splitsPair(units, at: location), !TextInsert.splitsPair(units, at: location + length)
        else { return .failed(.unsupported) }
        // 3. The expect check: byte for byte, never Unicode equivalence.
        guard UTF16Bytes.same(expect, Array(units[location..<location + length])) else {
            return .refused(.stale)
        }
        let restored = Array(units[..<location]) + Array(text.utf16) + Array(units[(location + length)...])
        // 4. Effect gate, then the range write.
        if let refusal = effectGate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        switch edit.setSelectedRange(node, location, length) {
        case .written: break
        case .timedOut: return .failed(.timeout)
        case .failed: return .failed(.axError)
        }
        let put = SelectionPut(executor: executor, passed: passed, node: node)
        // 5. Re-read: exactly the planned range, the value unchanged.
        guard let reread = edit.selectedRange(node), let current = edit.value(node),
            UTF16Bytes.same(current, units)
        else {
            put.back(to: selection, expecting: units, from: (location, length))
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.stale)
        }
        if reread.location != location || reread.length != length {
            // The app took another range than asked: put the user's selection back.
            put.back(to: selection, expecting: units, from: reread)
            return .failed(.noEffect)
        }
        // 6. Effect gate, then the one text write.
        if let refusal = effectGate(passed) {
            put.back(to: selection, expecting: units, from: (location, length))
            return .refused(refusal)
        }
        let write = edit.setSelectedText(node, text)
        let wrote = world.nowNs()
        let readBack = edit.value(node)
        let timing = (act: ActExecutor.micros(wrote - start), verify: ActExecutor.micros(since: wrote, world))
        func result(_ status: ActStatus, _ reason: ActReason?) -> Outcome {
            Outcome(status: status, reason: reason, actUs: timing.act, verifyUs: timing.verify)
        }
        guard let readBack else { return result(.unverifiable, nil) }
        let caret = location + text.utf16.count
        if UTF16Bytes.same(readBack, restored) {
            put.back(
                to: shifted(selection, location, length, text.utf16.count), expecting: restored,
                from: (caret, 0))
            return result(.verified, nil)
        }
        guard UTF16Bytes.same(readBack, units) else { return result(.failed, .mismatch) }
        put.back(to: selection, expecting: units, from: (location, length))
        switch write {
        case .written: return result(.failed, .noEffect)
        case .failed: return result(.failed, .axError)
        case .timedOut: return result(.unverifiable, nil)
        }
    }

    /// Latch, Live, the judged focus, Secure Event Input, then the sleep gap and expiry (`ActExecutor.gate`).
    private func effectGate(_ passed: ActChecks.Passed) -> ActReason? {
        if let refusal = checks.held(for: passed) { return refusal }
        if let refusal = executor.focusHolds(passed) { return refusal }
        if world.secureInputOn() { return .secureField }
        return executor.gate(passed)
    }

    /// V10: where the user's selection goes after a restore that replaced `length` units at `location` with
    /// `inserted` units: before the span unchanged, after it shifted, overlapping it a caret after the text.
    func shifted(_ selection: (location: Int, length: Int), _ location: Int, _ length: Int, _ inserted: Int)
        -> (location: Int, length: Int)
    {
        if selection.location + selection.length <= location { return selection }
        if selection.location >= location + length {
            return (selection.location - length + inserted, selection.length)
        }
        return (location + inserted, 0)
    }
}

/// V10: puts a selection back, behind the effect gate, only if the field holds exactly `expecting` and the
/// selection is still where the restore left it. A skip logs a cause code only; it never changes the outcome.
private struct SelectionPut {
    let executor: ActExecutor
    let passed: ActChecks.Passed
    let node: AXNode

    func back(
        to wanted: (location: Int, length: Int), expecting: [UInt16], from left: (location: Int, length: Int)
    ) {
        let world = executor.world
        let edit = world.edit
        func skip(_ cause: String) { executor.note("restore.skipped \(passed.body.actionId) \(cause)") }
        if executor.checks.held(for: passed) != nil { return skip("stopped") }
        if executor.focusHolds(passed) != nil { return skip("focus") }
        if world.secureInputOn() { return skip("secure") }
        if executor.gate(passed) != nil { return skip("expired") }
        guard let now = edit.selectedRange(node), now.location == left.location, now.length == left.length
        else {
            return skip("moved")
        }
        guard let field = edit.value(node), UTF16Bytes.same(field, expecting) else { return skip("value") }
        if wanted.location == now.location, wanted.length == now.length { return }
        if edit.setSelectedRange(node, wanted.location, wanted.length) != .written { skip("failed") }
    }
}
