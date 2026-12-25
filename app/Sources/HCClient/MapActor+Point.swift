import Foundation
import HCAccess
import HCInput
import HCProtocol

/// The map actor's click point (docs/engine/plan.md § 10.5 step 3): a point where the target itself answers,
/// checked twice. Reads only; nothing here posts or moves.
extension MapActor {
    /// The centre, unless another control answers there; then the next clear point. Each point is checked
    /// twice ~50 ms apart (Chromium's first answer may be an estimate), accepting the target, its child or its
    /// parent.
    func clearPoint(_ box: AXRect, _ target: AXNode, _ judged: MapJudged, _ pid: Int32) -> (
        InputPoint, AXNode
    )? {
        let fractions: [(Double, Double)] = [(0.5, 0.5), (0.25, 0.5), (0.75, 0.5), (0.5, 0.25), (0.5, 0.75)]
        // a link wrapped over two lines: its box centre can fall between the lines, where only a wrapper
        // answers and a click does nothing; first look for a point on the target's own text
        // 2026-12-26 (forms): over an absolutely placed picker, Chromium's hit test answers controls beneath it
        // at some points of a small button and the button itself at others: the quarter points are tried too
        let quarters: [(Double, Double)] = [(0.75, 0.75), (0.25, 0.75), (0.75, 0.25), (0.25, 0.25)]
        let own: [(Double, Double)] = fractions + quarters + [(0.15, 0.25), (0.15, 0.75)]
        let parent = ax.parent(target)
        func at(_ p: InputPoint, strict: Bool) -> AXNode? {
            let hit = hitAt(pid, p.x, p.y)
            if strict { return within(hit, target) ? target : nil }
            if accepts(hit, target, parent) { return target }
            return twin(hit, judged, box)
        }
        for (strict, list) in [(true, own), (false, fractions)] {
            for (fx, fy) in list {
                let p = InputPoint(x: box.x + box.width * fx, y: box.y + box.height * fy)
                guard let first = at(p, strict: strict) else { continue }
                world.sleepMs(Self.pointGapMs)
                if let second = at(p, strict: strict), second == first { return (p, second) }
            }
        }
        return nil
    }

    /// The hit is the target or one of its descendants (<= 4 levels: text inside a link).
    func within(_ hit: AXNode?, _ target: AXNode) -> Bool {
        var node = hit
        for _ in 0..<5 {
            guard let at = node else { return false }
            if at == target { return true }
            node = ax.parent(at)
        }
        return false
    }

    /// A re-rendered copy of the target answering at the point: the hit (or one of its two parents) with the
    /// judged role and label (as the map computes them) and a frame within 4 points of the target's.
    func twin(_ hit: AXNode?, _ judged: MapJudged, _ box: AXRect) -> AXNode? {
        var node = hit
        var below: [AXNode] = []
        for _ in 0..<3 {
            guard let at = node else { return nil }
            let r = ax.read(at)
            if r.status == .ok, let f = r.frame,
                f.intersection(box).map({ $0.close(to: box, within: 4) }) == true,
                same(at, judged)
            {
                // re-check MEDIUM: a hit below the twin must be no control of its own (readable, no AXPress)
                let inert = below.allSatisfy { n in ax.actions(n).map { !$0.contains("AXPress") } ?? false }
                return inert ? at : nil
            }
            below.append(at)
            node = ax.parent(at)
        }
        return nil
    }

    /// The raw hit-test answer is the target, one of its descendants (≤ 4 levels: text inside a link), or one
    /// of its ancestors (≤ 4 levels) that lists no AXPress of its own and whose frame holds the target's
    /// (Chromium often answers with a wrapper). No answer, or anything else, is not the target.
    func accepts(_ hit: AXNode?, _ target: AXNode, _ parent: AXNode?) -> Bool {
        guard let hit else { return false }
        if hit == target { return true }
        var up = ax.parent(hit)
        for _ in 0..<4 {
            guard let at = up else { break }
            if at == target { return true }
            up = ax.parent(at)
        }
        guard let targetFrame = ax.read(target).frame else { return false }
        var above = parent
        for _ in 0..<4 {
            guard let at = above else { return false }
            if at == hit {
                let r = ax.read(at)
                // re-check HIGH: actions that can't be read count as clickable (fail closed)
                guard r.status == .ok, let f = r.frame, let names = ax.actions(at), !names.contains("AXPress")
                else {
                    return false
                }
                return f.x <= targetFrame.x + 0.5 && f.y <= targetFrame.y + 0.5
                    && f.x + f.width >= targetFrame.x + targetFrame.width - 0.5
                    && f.y + f.height >= targetFrame.y + targetFrame.height - 0.5
            }
            above = ax.parent(at)
        }
        return false
    }
}
