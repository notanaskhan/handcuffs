import HCAccess

/// 2026-12-25 (live: an Electron notes app answered `AXUIElementCopyElementAtPosition` inside its "New note"
/// button with its menu bar, so the judged element and the one re-read before the post never matched and every
/// click was refused as stale; with the app in front its answer was a page-sized unlabelled group over the header).
/// When the hit-test's answer doesn't contain the point, or is a plain container (no AXPress of its own) with a
/// smaller element at the point, the element is found by geometry: in the app's window under the point, the
/// smallest element whose frame contains it (live: 2–7 ms, the button itself). Both the judgement and the
/// pre-post check use this, so they agree. A clickable container (a real overlay with a handler) is kept.
enum CuHit {
    static let budget = 3000
    static let maxChildren = 200

    static let containers: Set<String> = [
        "AXGroup", "AXGenericElement", "AXUnknown", "AXScrollArea", "AXWebArea",
    ]

    struct Read {
        var role: String?
        var frame: AXRect?
        var children: [AXNode]
    }

    /// `hit`: the hit-test's answer; `app`: the application element; `read`: one batched read.
    static func element(
        hit: AXNode?, app: AXNode, x: Double, y: Double, read: (AXNode) -> Read?,
        actions: (AXNode) -> [String]?
    ) -> AXNode? {
        var keepUnder = Double.infinity  // a container answer: only a smaller element replaces it
        if let hit, let facts = read(hit), let frame = facts.frame, contains(frame, x, y) {
            guard containers.contains(facts.role ?? ""), let names = actions(hit), !names.contains("AXPress")
            else {
                return hit
            }
            keepUnder = frame.width * frame.height
        }
        guard let root = read(app) else { return hit }
        for window in root.children {
            guard let facts = read(window), facts.role == "AXWindow", let frame = facts.frame,
                contains(frame, x, y)
            else { continue }
            var left = budget
            var best: (node: AXNode, area: Double)?
            smallest(facts.children, x, y, read, &left, &best)
            guard let best, best.area < keepUnder else { return hit }
            return best.node
        }
        return hit
    }

    private static func smallest(
        _ nodes: [AXNode], _ x: Double, _ y: Double, _ read: (AXNode) -> Read?, _ left: inout Int,
        _ best: inout (node: AXNode, area: Double)?
    ) {
        for node in nodes {
            guard left > 0 else { return }
            left -= 1
            guard let facts = read(node), let f = facts.frame, contains(f, x, y) else { continue }
            let area = f.width * f.height
            if best == nil || area <= best!.area { best = (node, area) }
            smallest(facts.children, x, y, read, &left, &best)
        }
    }

    static func contains(_ f: AXRect, _ x: Double, _ y: Double) -> Bool {
        f.width > 0 && f.height > 0 && x >= f.x && x < f.x + f.width && y >= f.y && y < f.y + f.height
    }
}
