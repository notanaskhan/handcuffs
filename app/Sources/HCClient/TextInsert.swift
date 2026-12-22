import Foundation
import HCAccess
import HCProtocol

/// F058: what an insert is about to do, made before its first write (the executor's `onPlan` test seam).
/// F062 journals in the brain instead (ADR 0048), so production records nothing here. It carries the typed
/// text, so its description, debug description and mirror show ids and offsets only (contract § 5 I8).
public struct InsertPlan: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible,
    CustomReflectable
{
    public let agent: String
    public let actionID: String
    public let pid: Int32
    public let bundleID: String
    public let fingerprint: String
    /// UTF-16 offset of the insertion point; the replaced length is always 0.
    public let location: Int
    public let length: Int
    public let oldText: String
    public let newText: String

    public var description: String {
        "InsertPlan(\(agent) \(actionID) pid \(pid) \(bundleID) at \(location) length \(length))"
    }

    public var debugDescription: String { description }

    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "agent": agent, "actionID": actionID, "pid": pid, "bundleID": bundleID, "location": location,
                "length": length,
            ], displayStyle: .struct)
    }
}

/// F058 Rev 2 R2: field text is compared code unit by code unit. Swift `String ==` compares canonical
/// equivalence (é == e + U+0301), which would call a changed field unchanged.
enum UTF16Bytes {
    static func same(_ a: String, _ b: [UInt16]) -> Bool { Array(a.utf16) == b }
}

/// F058 (docs/sprints/F058.md § 1 with Rev 2, ADR 0041): `insert` at end, start or the empty selection, on
/// the ladder's `Passed` target only. Plan from bounded reads → effect gate → range write (location, 0) →
/// re-read (range and value unchanged, else stale) → effect gate → one `kAXSelectedText` write → byte-exact
/// read-back → for end/start, the user's selection put back behind its own gate. Never a value write, never a
/// retry. Every AX call goes through the wiring's per-element timeout. keystroke-typing (F184): when the text
/// write reads back unchanged (written or failed) or `kAXSelectedText` isn't settable, `TextType` types the
/// same text at the caret instead, under its own per-key checks.
struct TextInsert {
    typealias Outcome = ActExecutor.Outcome

    static let singleLineRoles: Set<String> = ["AXTextField", "AXSearchField", "AXComboBox"]
    static let lineBreaks: Set<Unicode.Scalar> = ["\n", "\r", "\u{2028}", "\u{2029}"]

    let executor: ActExecutor
    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    func run(_ insert: String, at: InsertPosition, _ passed: ActChecks.Passed) -> Outcome {
        // 1. Refusals with no effect: text roles only, the judged focus is the target, no empty text, no line
        //    break into a single-line field.
        guard let node = passed.target, passed.focus == node, let pid = passed.pid,
            let role = passed.targetRole, ActChecks.textRoles.contains(role), !insert.isEmpty
        else { return .failed(.unsupported) }
        if Self.singleLineRoles.contains(role),
            insert.unicodeScalars.contains(where: Self.lineBreaks.contains)
        {
            return .failed(.unsupported)
        }
        // 2. Bounded reads: value, selection, both attributes settable.
        let edit = world.edit
        guard let original = edit.value(node) else {
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        }
        if let refusal = checks.held(for: passed) { return .refused(refusal) }
        guard let range = edit.selectedRange(node), edit.canSetSelectedRange(node) else {
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        }
        let canText = edit.canSetSelectedText(node)  // F184: not settable, the text is typed instead
        guard canText || TextType.chunks(insert, role: role) != nil else {
            return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        }
        let units = Array(original.utf16)
        // Security review L1: no addition, so a hostile CFRange (location Int.max) can't overflow and trap.
        guard range.location >= 0, range.length >= 0, range.location <= units.count,
            range.length <= units.count - range.location
        else {
            return .failed(.unsupported)  // the app's value and selection disagree: don't guess
        }
        // Never over the user's selection.
        if at == .selection, range.length > 0 { return .failed(.unsupported) }
        // 3. Plan.
        let location: Int
        switch at {
        case .end: location = units.count
        case .start: location = 0
        case .selection: location = range.location
        }
        if Self.splitsPair(units, at: location) { return .failed(.unsupported) }
        let typed = Array(insert.utf16)
        let target = Array(units[..<location]) + typed + Array(units[location...])
        executor.onPlan(
            InsertPlan(
                agent: passed.agent, actionID: passed.body.actionId, pid: pid,
                bundleID: passed.body.app.bundleId,
                fingerprint: passed.body.target?.fingerprint ?? "", location: location, length: 0,
                oldText: "",
                newText: insert))
        // 4–5. Effect gate, then the range write.
        if let refusal = effectGate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        switch edit.setSelectedRange(node, location, 0) {
        case .written: break
        case .timedOut: return .failed(.timeout)  // no text written; at most the caret moved
        case .failed: return .failed(.axError)
        }
        // 6. Re-read: the range must be the planned point and the value unchanged (Rev 2 R5, LOW).
        guard let reread = edit.selectedRange(node), let current = edit.value(node),
            UTF16Bytes.same(current, units), reread.length == 0
        else { return checks.held(for: passed).map(Outcome.refused) ?? .failed(.stale) }
        if reread.location != location { return .failed(.noEffect) }  // the range write was ignored
        func typedInstead(_ fallback: Outcome) -> Outcome {
            let spot = TextType.Spot(before: units, location: location, replaced: 0, completes: false)
            let outcome = TextType(executor: executor).run(
                insert, node: node, spot: spot, fallback: fallback, passed)
            if outcome.range != nil, at != .selection, range.location != location || range.length > 0 {
                restore(node, range, location: location, count: typed.count, target, passed)
            }
            return outcome
        }
        if !canText { return typedInstead(.failed(.unsupported)) }  // F184: no AX text write here
        // 7–8. Effect gate, then the one text write.
        if let refusal = effectGate(passed) { return .refused(refusal) }
        let write = edit.setSelectedText(node, insert)
        let wrote = world.nowNs()
        // 9. Byte-exact read-back.
        let readBack = edit.value(node)
        let timing = (act: ActExecutor.micros(wrote - start), verify: ActExecutor.micros(since: wrote, world))
        func result(_ status: ActStatus, _ reason: ActReason?) -> Outcome {
            Outcome(status: status, reason: reason, actUs: timing.act, verifyUs: timing.verify)
        }
        guard let readBack else { return result(.unverifiable, nil) }
        if UTF16Bytes.same(readBack, target) {
            // F062 (REQUIRED item (b)): one caret read right after the read-back proves where the text landed.
            let caret = edit.selectedRange(node)
            var verified = result(.verified, nil)
            verified.range = ActExecutor.provenRange(location: location, count: typed.count, caret: caret)
            if at != .selection, range.location != location || range.length > 0 {
                restore(node, range, location: location, count: typed.count, target, passed)
            }
            return verified
        }
        guard UTF16Bytes.same(readBack, units) else { return result(.failed, .mismatch) }
        switch write {
        case .written: return typedInstead(result(.failed, .noEffect))  // F184: the write was ignored
        case .failed: return typedInstead(result(.failed, .axError))
        case .timedOut: return result(.unverifiable, nil)  // a late write may still land
        }
    }

    /// Latch, Live, the judged focus, Secure Event Input, then the sleep gap and expiry (`ActExecutor.gate`).
    private func effectGate(_ passed: ActChecks.Passed) -> ActReason? {
        if let refusal = checks.held(for: passed) { return refusal }
        if let refusal = executor.focusHolds(passed) { return refusal }
        if world.secureInputOn() { return .secureField }
        return executor.gate(passed)
    }

    /// 10 (Rev 2 R8): puts the user's selection back, shifted past the insert, only if nothing moved it and the
    /// field still holds exactly the inserted value. Never changes the outcome; a skip logs a cause code only.
    private func restore(
        _ node: AXNode, _ original: (location: Int, length: Int), location: Int, count: Int,
        _ target: [UInt16],
        _ passed: ActChecks.Passed
    ) {
        let edit = world.edit
        func skip(_ cause: String) {
            executor.note("insert.restore_skipped \(passed.body.actionId) \(cause)")
        }
        if let held = checks.held(for: passed) { return skip(held == .notArmed ? "not_live" : "stopped") }
        if executor.focusHolds(passed) != nil { return skip("focus") }
        if world.secureInputOn() { return skip("secure") }
        if let refusal = executor.gate(passed) { return skip(refusal == .expired ? "expired" : "stopped") }
        guard let caret = edit.selectedRange(node), caret.location == location + count, caret.length == 0
        else {
            return skip("moved")
        }
        guard let field = edit.value(node), UTF16Bytes.same(field, target) else { return skip("value") }
        let shifted = original.location >= location ? original.location + count : original.location
        if edit.setSelectedRange(node, shifted, original.length) != .written { skip("failed") }
    }

    /// The offset falls between the two halves of a surrogate pair (Rev 2 R3).
    static func splitsPair(_ units: [UInt16], at offset: Int) -> Bool {
        guard offset > 0, offset < units.count else { return false }
        return UTF16.isLeadSurrogate(units[offset - 1]) && UTF16.isTrailSurrogate(units[offset])
    }
}
