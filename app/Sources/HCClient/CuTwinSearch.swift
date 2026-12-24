import Foundation
import HCAccess

/// click-identity (ADR 0082): the bounded walk of the judged element's window for elements with its role and
/// label near its frame (the candidates `CuIdentity` filters again). Breadth first from the window; a subtree
/// whose frame is known (non-zero) and misses the search region is skipped; at most `maxNodes` reads and `budgetMs`.
/// Reads go through `read` (one batched IPC call per element in the real wiring), so tests run it on fakes.
public enum CuTwinSearch {
    public static let maxNodes = 1500
    public static let maxChildren = 400
    public static let budgetMs = 150

    public static func find(
        window: AXNode, role: String, label: String, region: AXRect,
        read: (AXNode) -> AXBatchFacts?, elapsedMs: () -> Int
    ) -> [AXNode] {
        var queue: [AXNode] = [window]
        var head = 0
        var seen: Set<AXNode> = [window]
        var found: [AXNode] = []
        while head < queue.count, head < maxNodes, elapsedMs() < budgetMs {
            let at = queue[head]
            head += 1
            guard let facts = read(at) else { continue }
            // a zero-area frame (a web group that only wraps) tells nothing about where its children are
            if let frame = facts.frame, CuIdentity.usable(frame), frame.width > 0, frame.height > 0,
                !intersects(frame, region), at != window
            {
                continue
            }
            if facts.role == role, CuIdentity.labelsMatch(facts.label, label) { found.append(at) }
            for child in facts.children where !seen.contains(child) {
                seen.insert(child)
                queue.append(child)
            }
        }
        return found
    }

    /// The judged frame grown by `CuIdentity.nearPt` on every side.
    public static func region(around frame: AXRect) -> AXRect {
        let pad = CuIdentity.nearPt
        return AXRect(
            x: frame.x - pad, y: frame.y - pad, width: frame.width + 2 * pad, height: frame.height + 2 * pad)
    }

    static func intersects(_ a: AXRect, _ b: AXRect) -> Bool {
        a.x <= b.x + b.width && b.x <= a.x + a.width && a.y <= b.y + b.height && b.y <= a.y + a.height
    }
}
