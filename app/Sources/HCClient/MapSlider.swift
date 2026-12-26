import Foundation
import HCAccess
import HCInput
import HCProtocol

/// Release 3 sliders (docs/engine/plan.md § 5 R3.3; protocol v1.29 `slide`): an AXSlider (or a stand-alone
/// AXIncrementor) set to the value named ("30%", "200", "min", "max"), with real input only (the map's
/// accessibility seam is read-only; § 2 replaces accessibility actions on web pages with real events):
/// 1. focus by a click on the thumb (where the value already is, so the click changes nothing by itself);
/// 2. keys: Home / End for the ends, else one arrow measures the step, then as many arrows as are left (at most
///    `maxKeys`);
/// 3. else a drag of the thumb to the value's place on the track, then arrows for the last steps.
/// Then the value must read as asked (within half a step). The value stays on this Mac.
extension MapActor {
    static let maxKeys = 120
    static let thumbPt = 8.0
    static let sliders: Set<String> = ["AXSlider", "AXIncrementor"]

    struct Range: Equatable {
        var value: Double
        var min: Double
        var max: Double
        var vertical: Bool
        var fraction: Double { max > min ? (value - min) / (max - min) : 0 }
    }

    func range(_ node: AXNode) -> Range? {
        let r = ax.read(node)
        guard r.status == .ok, !r.secure, let v = ax.value(node, max: 24).flatMap(Double.init),
            let lo = ax.attribute(node, "AXMinValue", max: 24).flatMap(Double.init),
            let hi = ax.attribute(node, "AXMaxValue", max: 24).flatMap(Double.init), hi > lo, v.isFinite
        else { return nil }
        let vertical = ax.attribute(node, "AXOrientation", max: 40) == "AXVerticalOrientation"
        return Range(value: v, min: lo, max: hi, vertical: vertical)
    }

    /// "min", "max", "30%" / "30 percent" (of the range), else a number in the slider's own units; clamped.
    static func wanted(_ text: String, _ r: Range) -> Double? {
        let t = MapForms.fold(text).replacingOccurrences(of: ",", with: "")
            .trimmingCharacters(in: CharacterSet(charactersIn: "$€£¥ "))  // "$500" on a price or tip slider
        if ["min", "minimum", "lowest", "0%"].contains(t) { return r.min }
        if ["max", "maximum", "highest", "100%"].contains(t) { return r.max }
        var number = t
        var percent = false
        for tail in ["%", " %", " percent", "percent"] where number.hasSuffix(tail) {
            number = String(number.dropLast(tail.count))
            percent = true
        }
        guard let n = Double(number.trimmingCharacters(in: .whitespaces)), n.isFinite else { return nil }
        let v = percent ? r.min + (r.max - r.min) * n / 100 : n
        return Swift.min(r.max, Swift.max(r.min, v))
    }

    /// The thumb's centre for `fraction` of the track (Chromium's thumb is about 16 pt wide).
    static func thumb(_ f: AXRect, _ fraction: Double, vertical: Bool) -> InputPoint {
        let p = Swift.min(1, Swift.max(0, fraction))
        if vertical {
            let inset = Swift.min(Self.thumbPt, f.height / 2)
            return InputPoint(x: f.x + f.width / 2, y: f.y + f.height - inset - p * (f.height - 2 * inset))
        }
        let inset = Swift.min(Self.thumbPt, f.width / 2)
        return InputPoint(x: f.x + inset + p * (f.width - 2 * inset), y: f.y + f.height / 2)
    }

    /// `slide` as a map action's answer (timings split like `form`'s).
    func slid(
        _ text: String?, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed,
        _ pid: Int32, _ timings: MapTimings
    ) -> Done {
        var timings = timings
        let t1 = nowMs()
        guard let text, !text.isEmpty, text.count <= 40, !text.contains(where: \.isNewline) else {
            return Self.ended(.unsupported, .keys, timings)
        }
        let verdict = slide(text, el, judged, snap, passed, pid, &timings)
        let acted = nowMs() - t1
        timings.verifyMs = min(acted, verdict.verifyMs)
        timings.actMs = max(0, acted - timings.checkMs - timings.verifyMs)
        let route = verdict.route ?? .keys
        if let reason = verdict.reason { return Self.ended(reason, route, timings) }
        return Done(
            status: .done, reason: nil,
            outcome: MapOutcome(
                outcome: verdict.outcome, effectSeen: verdict.effect, routeUsed: route, timings: timings))
    }

    func slide(
        _ text: String, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot, _ passed: CuChecks.Passed,
        _ pid: Int32, _ timings: inout MapTimings
    ) -> Verdict {
        guard Self.sliders.contains(el.role), let start = range(el.node), let goal = Self.wanted(text, start)
        else { return .failed(.unsupported) }
        let tolerance = Swift.max((start.max - start.min) * 0.002, 1e-9)
        func near(_ r: Range?, _ step: Double) -> Bool {
            guard let r else { return false }
            return abs(r.value - goal) <= Swift.max(tolerance, abs(step) / 2 + 1e-9)
        }
        if near(start, 0) { return .already }
        let c0 = nowMs()
        guard let frame = stableFrame(el, judged), snap.visible.map({ $0.intersection(frame) != nil }) ?? true
        else { return .failed(.stale) }
        timings.checkMs = nowMs() - c0
        // 1. focus: a click on the thumb where the value is now
        let app = ax.application(pid: pid)
        if !holdsFocus(ax.focused(app), el.node) {
            let at = Self.thumb(frame, start.fraction, vertical: start.vertical)
            let parent = ax.parent(el.node)
            if let refusal = press(
                at, passed, pid,
                still: {
                    same(el.node, judged) && accepts(hitAt(pid, at.x, at.y), el.node, parent)
                })
            {
                return .failed(refusal)
            }
            _ = waitFor(Self.focusWaitMs, passed) { holdsFocus(ax.focused(app), el.node) }
        }
        var route: MapRoute = .keys
        var step = 0.0
        if holdsFocus(ax.focused(app), el.node) {
            step = keysTo(goal, el, judged, passed, pid)
        }
        // 3. a drag of the thumb when keys did nothing or could not get there
        if !near(range(el.node), step), let now = range(el.node) {
            route = .drag
            let from = Self.thumb(frame, now.fraction, vertical: now.vertical)
            let to = Self.thumb(frame, (goal - now.min) / (now.max - now.min), vertical: now.vertical)
            if let refusal = thumbDrag(from, to, el, judged, passed, pid) { return .failed(refusal) }
            if holdsFocus(ax.focused(app), el.node), step != 0 { _ = keysTo(goal, el, judged, passed, pid) }
        }
        let v0 = nowMs()
        let seen = waitFor(Self.verifyFormMs, passed) { near(range(el.node), step) }
        var verdict = Verdict(verifyMs: nowMs() - v0)
        verdict.route = route
        switch seen {
        case .some(true): (verdict.outcome, verdict.effect) = (.confirmed, .control)
        case .some(false):
            let moved = range(el.node).map { abs($0.value - start.value) > tolerance } ?? false
            (verdict.outcome, verdict.effect) = moved ? (.uncertain, .control) : (.noEffect, .none)
        case .none: verdict.outcome = .uncertain
        }
        return verdict
    }

    /// Arrow keys (Home / End for the ends) on the focused slider, re-checked before each key; returns the
    /// measured step (0 when a key moved nothing).
    func keysTo(
        _ goal: Double, _ el: MapElement, _ judged: MapJudged, _ passed: CuChecks.Passed, _ pid: Int32
    )
        -> Double
    {
        guard let now = range(el.node) else { return 0 }
        let up = now.vertical ? "up" : "right"
        let down = now.vertical ? "down" : "left"
        if goal == now.max || goal == now.min {
            if keyOn(el, judged, goal == now.max ? "end" : "home", passed, pid) != nil { return 0 }
            _ = waitFor(300, passed) { range(el.node)?.value == goal }
            if range(el.node)?.value == goal { return 1e-6 }  // at the end: keys work, no step measured
        }
        guard keyOn(el, judged, goal > now.value ? up : down, passed, pid) == nil else { return 0 }
        var after = now
        _ = waitFor(300, passed) {
            after = range(el.node) ?? after
            return after.value != now.value
        }
        let step = abs(after.value - now.value)
        guard step > 0 else { return 0 }
        let left = Int(((goal - after.value) / step).rounded())
        guard abs(left) <= Self.maxKeys else { return step }
        for _ in 0..<abs(left) {
            if keyOn(el, judged, left > 0 ? up : down, passed, pid) != nil { break }
            world.sleepMs(Self.eventGapMs)
        }
        return step
    }

    /// The thumb pressed, moved in steps and released, behind the usual checks (the slider still the judged one
    /// and answering at the thumb right before the button goes down).
    func thumbDrag(
        _ from: InputPoint, _ to: InputPoint, _ el: MapElement, _ judged: MapJudged,
        _ passed: CuChecks.Passed,
        _ pid: Int32
    ) -> InputReason? {
        if let refusal = input.held(passed) { return refusal }
        for p in [from, to] {
            if world.ownCover(p) == .blocking { return .busy }
            let owner = world.appAt(p)
            guard owner?.pid == pid else { return owner == nil ? .stale : .covered }
        }
        if let refusal = moveTo(from, pid) { return refusal }
        world.sleepMs(Self.eventGapMs)
        let parent = ax.parent(el.node)
        guard same(el.node, judged), accepts(hitAt(pid, from.x, from.y), el.node, parent) else {
            return .stale
        }
        let down = leftDown(from, passed, pid)
        guard input.posted(down) else { return input.failure(down) }
        var last = from
        for step in 1...8 {
            world.sleepMs(Self.dragStepMs)
            let t = Double(step) / 8
            let at = InputPoint(x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t)
            if input.held(passed) != nil || !input.posted(input.ledger.motion(.drag, at: at, pid: pid)) {
                backTo(from, from: last, pid)
                leftUp(from, passed, pid)
                return input.held(passed) ?? .failed
            }
            last = at
        }
        // review MEDIUM: the slider (or its thumb) still answers where the button comes up
        guard same(el.node, judged), accepts(hitAt(pid, to.x, to.y), el.node, parent) else {
            backTo(from, from: to, pid)
            leftUp(from, passed, pid)
            return .stale
        }
        let up = leftUp(to, passed, pid)
        return input.posted(up) ? nil : input.failure(up)
    }
}
