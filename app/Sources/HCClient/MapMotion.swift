import Foundation
import HCAccess
import HCInput
import HCProtocol

/// Release 3 (docs/engine/plan.md § 5 R3.3; protocol v1.29): pointer motions on the live map, real events
/// only, every one through the HeldLedger with the user's input, the latch, Live and the task fence re-read
/// before it. `hover` rests the pointer on the judged element (a hover menu opens; the brain maps again and
/// presses the item as its own gated `click`); `drag` presses the judged source, moves in steps and releases
/// on the judged drop target: both ends are checked like a click point before the button goes down, the drop
/// target is re-read (same role, label and secure flag) and the drop point must still be on the judged app
/// right before the release, or the drag goes back to its start and releases there.
extension MapActor {
    static let dragSteps = 16
    static let dragStepMs = 15
    static let dragSettleMs = 60
    /// The first move after the button goes down (Chromium and HTML drag-and-drop start after a few points).
    static let dragStartPt = 6.0

    /// `hover`: a stable, clear point on the element, then the pointer moves there (no button).
    func hover(
        _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot, _ passed: CuChecks.Passed, _ pid: Int32,
        _ timings: inout MapTimings
    ) -> InputReason? {
        let c0 = nowMs()
        guard let frame = stableFrame(el, judged) else { return .stale }
        guard let visible = (snap.visible ?? frame).intersection(frame) else { return .outOfRange }
        guard let (point, node) = clearPoint(visible, el.node, judged, pid) else {
            timings.checkMs = nowMs() - c0
            return .covered
        }
        timings.checkMs = nowMs() - c0
        if let refusal = input.held(passed) { return refusal }
        if world.ownCover(point) == .blocking { return .busy }
        let owner = world.appAt(point)
        guard owner?.pid == pid else { return owner == nil ? .stale : .covered }
        guard same(node, judged) else { return .stale }
        return moveTo(point, pid)
    }

    /// The drop target named by `args.drop`: in the judged version, then the same node in `snap` (it must
    /// still read with the judged facts).
    func dropTarget(_ pid: Int32, _ args: MapActArgs, _ snap: MapSnapshot) -> MapElement? {
        guard let drop = args.drop,
            let judged = store.snapshot(pid, version: args.mapVersion)?.element(drop.elementId)
        else { return nil }
        let now = snap.elements.first { $0.node == judged.node } ?? judged
        return same(now.node, drop.judged) ? now : nil
    }

    /// `drag`: source and drop points checked like a click's (a clear point where each answers, twice), both
    /// on the judged app; then down at the source, moves in steps, and the release at the drop target after
    /// its re-check. A halt mid-way releases where it started (nothing dropped on anything else).
    func drag(
        _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot, _ passed: CuChecks.Passed, _ pid: Int32,
        _ args: MapActArgs, _ timings: inout MapTimings
    ) -> InputReason? {
        let c0 = nowMs()
        guard let drop = dropTarget(pid, args, snap), let dropJudged = args.drop?.judged else {
            return .stale
        }
        if drop.isSensitive || el.isSensitive { return .secureField }
        guard let frame = stableFrame(el, judged), let dropFrame = stableFrame(drop, dropJudged) else {
            return .stale
        }
        let within = snap.visible
        guard let from = (within ?? frame).intersection(frame),
            let to = (within ?? dropFrame).intersection(dropFrame)
        else { return .outOfRange }
        guard let (start, node) = clearPoint(from, el.node, judged, pid),
            let (end, target) = clearPoint(to, drop.node, dropJudged, pid)
        else {
            timings.checkMs = nowMs() - c0
            return .covered
        }
        timings.checkMs = nowMs() - c0
        if let refusal = input.held(passed) { return refusal }
        for p in [start, end] {
            if world.ownCover(p) == .blocking { return .busy }
            let owner = world.appAt(p)  // security pass MEDIUM 4: both ends on the judged app
            guard owner?.pid == pid else { return owner == nil ? .stale : .covered }
        }
        let parent = ax.parent(node)
        if let refusal = moveTo(start, pid) { return refusal }
        world.sleepMs(Self.eventGapMs)
        if let refusal = input.held(passed) { return refusal }
        guard same(node, judged), accepts(hitAt(pid, start.x, start.y), node, parent) else { return .stale }
        let down = leftDown(start, passed, pid)
        guard input.posted(down) else { return input.failure(down) }
        let release = { (at: InputPoint) -> InputReason? in
            let up = leftUp(at, passed, pid)
            return input.posted(up) ? nil : input.failure(up)
        }
        // a short first move starts the drag, then even steps to the drop point
        let dx = end.x - start.x
        let dy = end.y - start.y
        let length = max(1, (dx * dx + dy * dy).squareRoot())
        let nudge = InputPoint(
            x: start.x + dx / length * Self.dragStartPt, y: start.y + dy / length * Self.dragStartPt)
        var path = [nudge]
        for step in 1...Self.dragSteps {
            let t = Double(step) / Double(Self.dragSteps)
            path.append(InputPoint(x: start.x + dx * t, y: start.y + dy * t))
        }
        var last = start
        for at in path {
            world.sleepMs(Self.dragStepMs)
            if let refusal = input.held(passed) {  // review MEDIUM: back to the start, then released there
                backTo(start, from: last, pid)
                _ = release(start)
                return refusal
            }
            guard input.posted(input.ledger.motion(.drag, at: at, pid: pid)) else {
                backTo(start, from: last, pid)
                _ = release(start)
                return .failed
            }
            last = at
        }
        world.sleepMs(Self.dragSettleMs)
        // right before the release: nobody else's input, the drop target still the judged one AND still what
        // answers at the drop point (review HIGH 1: a page may move a delete zone under the pointer mid-drag;
        // the dragged element itself there is a sortable's live preview), the drop point still on the judged
        // app and clear of our windows; else back to the start and released there
        let owner = world.appAt(end)
        if let refusal = input.held(passed) {
            backTo(start, from: end, pid)
            _ = release(start)
            return refusal
        }
        let under = hitAt(pid, end.x, end.y)
        let landed = accepts(under, target, ax.parent(target)) || accepts(under, node, parent)
        guard owner?.pid == pid, world.ownCover(end) == OwnWindows.Cover.none, same(target, dropJudged),
            landed
        else {
            backTo(start, from: end, pid)
            _ = release(start)
            return .stale
        }
        return release(end)
    }

    /// Moves a held drag back to its start in a few steps (a cancelled drop lands where it began).
    func backTo(_ start: InputPoint, from end: InputPoint, _ pid: Int32) {
        for step in 1...4 {
            let t = Double(step) / 4
            let at = InputPoint(x: end.x + (start.x - end.x) * t, y: end.y + (start.y - end.y) * t)
            input.ledger.motion(.drag, at: at, pid: pid)
            world.sleepMs(Self.dragStepMs)
        }
    }
}
