import HCAccess

/// 2026-12-25 (live: an Electron notes app answered `AXUIElementCopyElementAtPosition` inside its "New note"
/// button with its menu bar, so the judged element and the one re-read before the post never matched and every
/// click was refused as stale; with the app in front its answer was a page-sized unlabelled group over the header).
/// When the hit-test's answer doesn't contain the point, or is a plain container (no AXPress of its own) with a
/// smaller element at the point, the element is found by geometry: in the app's frontmost window, the smallest
/// element whose frame contains it (live: 2–7 ms, the button itself). Both the judgement and the pre-post check
/// use this, so they agree. A clickable container (a real overlay with a handler) is kept.
///
/// Security review 2026-12-25: geometry knows no z-order, so it is used only when it can't pick something under
/// an overlay: no answer at all stays no answer; only the frontmost window is searched; and the answer is kept
/// whenever any element at the point that lists AXPress is neither the pick nor one of its ancestors (a
/// clickable sibling or overlay there means the smallest element may not be the one that gets the click).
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

    /// `hit`: the hit-test's answer; `app`: the application element; `front`: the app's focused (else main)
    /// window, nil when unreadable (then the first window the app lists, front to back); `read`: one batched
    /// read.
    static func element(
        hit: AXNode?, app: AXNode, x: Double, y: Double, front: AXNode? = nil, read: (AXNode) -> Read?,
        actions: (AXNode) -> [String]?
    ) -> AXNode? {
        guard let hit else { return nil }  // no answer: never a guess by geometry
        var keepUnder = Double.infinity  // a container answer: only a smaller element replaces it
        if let facts = read(hit), let frame = facts.frame, contains(frame, x, y) {
            guard containers.contains(facts.role ?? ""), let names = actions(hit), !names.contains("AXPress")
            else {
                return hit
            }
            keepUnder = frame.width * frame.height
        }
        let window: AXNode
        if let front {
            window = front
        } else {
            guard let root = read(app),
                let first = root.children.first(where: { read($0)?.role == "AXWindow" })
            else { return hit }
            window = first
        }
        guard let facts = read(window), facts.role == "AXWindow", let frame = facts.frame,
            contains(frame, x, y)
        else { return hit }
        var left = budget
        var found = Found()
        smallest(facts.children, x, y, read, actions, &left, path: [], &found)
        guard let best = found.best, best.area < keepUnder else { return hit }
        // a clickable element at the point outside the pick's own ancestry: keep the hit-test's answer
        let line = Set(best.path + [best.node])
        if found.pressable.contains(where: { !line.contains($0) }) { return hit }
        return best.node
    }

    struct Found {
        var best: (node: AXNode, area: Double, path: [AXNode])?
        var pressable: [AXNode] = []
    }

    private static func smallest(
        _ nodes: [AXNode], _ x: Double, _ y: Double, _ read: (AXNode) -> Read?,
        _ actions: (AXNode) -> [String]?,
        _ left: inout Int, path: [AXNode], _ found: inout Found
    ) {
        for node in nodes {
            guard left > 0 else { return }
            left -= 1
            guard let facts = read(node), let f = facts.frame, contains(f, x, y) else { continue }
            // re-check MEDIUM: actions that can't be read count as clickable (fail closed)
            if actions(node)?.contains("AXPress") ?? true { found.pressable.append(node) }
            let area = f.width * f.height
            if found.best == nil || area <= found.best!.area { found.best = (node, area, path) }
            smallest(facts.children, x, y, read, actions, &left, path: path + [node], &found)
        }
    }

    static func contains(_ f: AXRect, _ x: Double, _ y: Double) -> Bool {
        f.width > 0 && f.height > 0 && x >= f.x && x < f.x + f.width && y >= f.y && y < f.y + f.height
    }
}
