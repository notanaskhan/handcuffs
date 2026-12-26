import Foundation
import HCAccess
import HCProtocol

/// Forms on the live map (docs/engine/plan.md § 5 R2.3, § 10.5; protocol v1.28): `set` presses a checkbox,
/// radio or switch only when its state differs from the one asked for; `choose` sets a dropdown, a custom
/// listbox, a field with suggestions or a date field to the named value: open (or type), wait for the list,
/// press the option whose name matches (exact > starts with > contains, never Return to accept), then
/// verify the control. Every press is the real click of `click` (re-checked element, point and hit); the
/// gate judged the control and the value. Values stay on this Mac.
enum MapForms {
    /// Case-, accent- and width-free, whitespace collapsed (how a value is matched against option names).
    static func fold(_ s: String) -> String {
        s.folding(options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)
            .split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    static func same(_ a: String, _ b: String) -> Bool { fold(a) == fold(b) }

    /// 3 exact, 2 starts with, 1 contains (a whole word, or 4+ characters anywhere), 0 none.
    static func score(_ value: String, _ label: String) -> Int {
        let v = fold(value)
        let l = fold(label)
        guard !v.isEmpty, !l.isEmpty else { return 0 }
        if l == v { return 3 }
        if l.hasPrefix(v) { return 2 }
        let words = l.split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
        if words.contains(v) || (v.count >= 4 && l.contains(v)) { return 1 }
        let joined = " " + words.joined(separator: " ") + " "
        if joined.contains(" " + v + " ") { return 1 }
        // every word said is a word of the name ("Dubai DXB" -> "Dubai (DXB)")
        let said = v.split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
        return said.count > 1 && said.allSatisfy(words.contains) ? 1 : 0
    }

    /// The value's first word when it has more than one (a list's query), else nil.
    static func firstWord(_ value: String) -> String? {
        let words = value.split(whereSeparator: \.isWhitespace)
        guard words.count > 1, let first = words.first, first.count >= 2 else { return nil }
        return String(first)
    }

    /// Whether `text` holds `part` (folded), e.g. a control now showing the chosen option.
    static func holds(_ text: String?, _ part: String) -> Bool {
        guard let text, !part.isEmpty else { return false }
        return fold(text).contains(fold(part))
    }

    static let onOff: [String: Bool] = ["on": true, "off": false]
}

extension MapActor {
    static let verifyFormMs = 1500

    /// `choose` / `set`: the element was found, re-checked and is not sensitive.
    func form(
        _ kind: MapActKind, _ text: String?, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed, _ pid: Int32, _ timings: MapTimings
    ) -> Done {
        var timings = timings
        let t1 = nowMs()
        let route: MapRoute =
            kind == .choose && MapRoles.text.contains(el.role) ? .type : pressesNatively(el) ? .press : .click
        guard let text, !text.isEmpty, text.count <= 200, !text.contains(where: \.isNewline) else {
            return Self.ended(.unsupported, route, timings)
        }
        var verdict: Verdict
        if kind == .set {
            verdict = setState(text, el, judged, snap, passed, pid, &timings)
        } else if let date = MapDates.iso(text) {
            verdict = chooseDate(date, el, judged, snap, passed, pid, &timings)
        } else if MapRoles.text.contains(el.role) {
            verdict = suggest(text, el, judged, snap, passed, pid, &timings)
        } else {
            verdict = dropdown(text, el, judged, snap, passed, pid, &timings)
        }
        let acted = nowMs() - t1
        timings.verifyMs = min(acted, verdict.verifyMs)
        timings.actMs = max(0, acted - timings.checkMs - timings.verifyMs)
        if let reason = verdict.reason { return Self.ended(reason, route, timings) }
        return Done(
            status: .done, reason: nil,
            outcome: MapOutcome(
                outcome: verdict.outcome, effectSeen: verdict.effect, routeUsed: route, timings: timings))
    }

    /// What a form action ended with: a refusal / failure reason, or the judged outcome.
    struct Verdict {
        var outcome: MapActOutcome = .noEffect
        var effect: MapEffect = .none
        var reason: InputReason? = nil
        var verifyMs = 0
        /// v1.29 sliders: keys, or a drag of the thumb.
        var route: MapRoute? = nil

        static func failed(_ why: InputReason) -> Verdict { Verdict(reason: why) }
        /// Already as asked: nothing was pressed.
        static let already = Verdict(outcome: .confirmed, effect: .none)
    }

    /// A checkbox's, radio's or switch's state: its value ("1" / "0"), else its selected flag.
    func state(_ node: AXNode) -> Bool? {
        let r = ax.read(node)
        guard r.status == .ok, !r.secure else { return nil }
        if let v = ax.value(node, max: 4) {
            if v == "1" || v == "true" { return true }
            if v == "0" || v == "false" { return false }
            return nil  // mixed ("2") or unknown: never guessed
        }
        return r.selected
    }

    /// `set on|off`: pressed only when the state differs, then the state must read as asked.
    func setState(
        _ text: String, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot, _ passed: CuChecks.Passed,
        _ pid: Int32, _ timings: inout MapTimings
    ) -> Verdict {
        guard let want = MapForms.onOff[text],
            MapRoles.stateValued.contains(el.role) || el.subrole == "AXSwitch",
            let now = state(el.node)
        else { return .failed(.unsupported) }
        if now == want { return .already }
        if el.role == "AXRadioButton", !want { return .failed(.unsupported) }  // a radio is unset by another
        if let refusal = pressOrClick(el, judged, snap, passed, pid, &timings) { return .failed(refusal) }
        let v0 = nowMs()
        let seen = waitFor(Self.verifyFormMs, passed) { state(el.node) == want }
        var verdict = Verdict(verifyMs: nowMs() - v0)
        switch seen {
        case .some(true): (verdict.outcome, verdict.effect) = (.confirmed, .control)
        case .some(false): verdict.outcome = state(el.node) == now ? .noEffect : .uncertain
        case .none: verdict.outcome = .uncertain  // a stop or the user's input: never read as noEffect
        }
        return verdict
    }

    /// Polls every 100 ms up to `maxMs`: true once `check` holds, false at the deadline, nil when a stop or
    /// the user's input ends the wait.
    func waitFor(_ maxMs: Int, _ passed: CuChecks.Passed, _ check: () -> Bool) -> Bool? {
        var waited = 0
        while true {
            if check() { return true }
            if input.held(passed) != nil { return nil }
            if waited >= maxMs { return false }
            world.sleepMs(MapVerifier.pollMs)
            waited += MapVerifier.pollMs
        }
    }

    /// § 10.5 typing 2: select all, then confirm the whole value is selected before typing over it (Chrome can
    /// drop a select-all that follows the focusing click). Unknown selection (no such attributes): typed over.
    func selectAll(_ el: MapElement, _ passed: CuChecks.Passed, _ pid: Int32) -> InputReason? {
        for _ in 0..<3 {
            if let refusal = key("cmd+a", passed, pid) { return refusal }
            if selectedAll(el.node) != false { return nil }
            world.sleepMs(Self.pointGapMs)
            if selectedAll(el.node) != false { return nil }
        }
        return .failed  // never typed into the middle of what the field holds
    }

    func selectedAll(_ node: AXNode) -> Bool? {
        guard !ax.read(node).secure,
            let count = ax.attribute(node, "AXNumberOfCharacters", max: 12).flatMap({ Int($0) })
        else { return nil }
        if count == 0 { return true }
        guard let range = ax.attribute(node, "AXSelectedTextRange", max: 40) else { return nil }
        let parts = range.split(separator: ",").compactMap { Int($0) }
        guard parts.count == 2 else { return nil }
        return parts[0] == 0 && parts[1] >= count
    }
}
