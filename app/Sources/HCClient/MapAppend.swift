import Foundation
import HCAccess
import HCProtocol

/// v1.32 `append` (2026-12-26 editing): text added after what a field, text area or editor already holds. The
/// field is focused (clicked when it isn't), the caret moved to the end with cmd+Down (the Mac's "end of
/// document" in Cocoa text views, Chromium fields and editors) and confirmed there, nothing is ever selected
/// or replaced, then the text is typed. A leading line break ("\n", a new line; multi-line fields only) is
/// typed as shift+Return (a line break, never Return's send). Read-back: the character count grew by the
/// text's length and the caret is at the new end (the value itself, when it is short enough to read, ends
/// with the text). Values stay on this Mac.
extension MapActor {
    static let caretTries = 3
    static let appendVerifyMs = 1500

    func append(
        _ text: String?, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed, _ pid: Int32, _ timings: MapTimings
    ) -> Done {
        var timings = timings
        let t1 = nowMs()
        guard let text, !text.isEmpty, text.count <= 4000, MapRoles.text.contains(el.role) else {
            return Self.ended(.unsupported, .type, timings)
        }
        let newLine = text.first == "\n"
        let body = newLine ? String(text.dropFirst()) : text
        if body.contains(where: \.isNewline) || (newLine && el.role != "AXTextArea") {
            return Self.ended(.unsupported, .type, timings)  // one leading line break, in a text area only
        }
        let count0 = characters(el.node)
        if let refusal = focus(el, judged, snap, passed, pid, &timings) {
            return Self.ended(refusal, .type, timings)
        }
        if let refusal = caretToEnd(el, judged, passed, pid) { return Self.ended(refusal, .type, timings) }
        if newLine {
            if let refusal = still(el, judged, pid) ?? key("shift+return", passed, pid) {
                return Self.ended(refusal, .type, timings)
            }
        }
        if !body.isEmpty, let refusal = type(body, el, judged, passed, pid, replace: false) {
            return Self.ended(refusal, .type, timings)
        }
        let v0 = nowMs()
        let grown = text.utf16.count
        let seen = waitFor(Self.appendVerifyMs, passed) {
            appended(el.node, body, from: count0, grown: grown) == true
        }
        var outcome: MapActOutcome
        var effect: MapEffect = .none
        switch seen {
        case .some(true): (outcome, effect) = (.confirmed, .text)
        case .some(false):
            let now = characters(el.node)
            outcome = now != nil && now == count0 ? .noEffect : .uncertain  // unknown is never noEffect
            if outcome == .uncertain { effect = .text }
        case .none: outcome = .uncertain
        }
        timings.verifyMs = nowMs() - v0
        timings.actMs = max(0, nowMs() - t1 - timings.checkMs - timings.verifyMs)
        return Done(
            status: .done, reason: nil,
            outcome: MapOutcome(outcome: outcome, effectSeen: effect, routeUsed: .type, timings: timings))
    }

    /// The element's character count (never a secure field), or nil.
    func characters(_ node: AXNode) -> Int? {
        guard !ax.read(node).secure else { return nil }
        return ax.attribute(node, "AXNumberOfCharacters", max: 12).flatMap { Int($0) }
    }

    /// The selection as (location, length), or nil.
    func selection(_ node: AXNode) -> (Int, Int)? {
        guard !ax.read(node).secure, let range = ax.attribute(node, "AXSelectedTextRange", max: 40) else {
            return nil
        }
        let parts = range.split(separator: ",").compactMap { Int($0) }
        return parts.count == 2 ? (parts[0], parts[1]) : nil
    }

    /// Whether the caret sits at the end with nothing selected; nil when the field doesn't say.
    func caretAtEnd(_ node: AXNode) -> Bool? {
        guard let count = characters(node), let (at, length) = selection(node) else { return nil }
        return at >= count && length == 0
    }

    /// cmd+Down until the caret is confirmed at the end (a field that reports no caret: one cmd+Down);
    /// never typed into the middle of what the field holds.
    func caretToEnd(_ el: MapElement, _ judged: MapJudged, _ passed: CuChecks.Passed, _ pid: Int32)
        -> InputReason?
    {
        for _ in 0..<Self.caretTries {
            if let refusal = still(el, judged, pid) ?? key("cmd+down", passed, pid) { return refusal }
            world.sleepMs(Self.pointGapMs)
            switch caretAtEnd(el.node) {
            case .some(true), .none: return nil
            case .some(false): continue
            }
        }
        return .failed
    }

    /// The text landed at the end: the count grew by its length and the caret is at the new end; a value
    /// short enough to read also ends with it. nil when the field doesn't say.
    func appended(_ node: AXNode, _ body: String, from count0: Int?, grown: Int) -> Bool? {
        let now = characters(node)
        if let count0, let now, now != count0 + grown || caretAtEnd(node) == false { return false }
        if now.map({ $0 <= 4000 }) ?? true, !body.isEmpty, let v = ax.value(node, max: 4000) {
            return MapForms.fold(v).hasSuffix(MapForms.fold(body))
        }
        return count0 != nil && now != nil ? true : nil
    }
}
