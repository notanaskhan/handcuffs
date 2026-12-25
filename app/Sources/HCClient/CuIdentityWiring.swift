import Foundation
import HCAccess
import HCInput

/// click-identity (ADR 0082): the real reads behind `CuWorld.chain` and `CuWorld.candidates`. Built only by
/// `CuWiring` (which passes its real backends in); compiled, never run by tests. Read-only AX (hit-test, parent links, batched attribute reads).
enum CuIdentityWiring {
    static let timeout = 0.1
    static let chainDepth = 12
    static let batch = RealAXBatchRead()
    static let front = RealMapAX()  // the focused / main window read (read-only)

    /// The element at the point: the hit-test's answer when it contains the point, else found by geometry
    /// (CuHit: an app whose hit-test answers with its menu bar).
    static func hit(
        _ hitTest: RealAXHitTest, _ ax: RealAXPressBackend, pid: Int32, point: InputPoint, timeout: Double
    )
        -> AXNode?
    {
        let found = hitTest.element(pid: pid, x: point.x, y: point.y, timeout: timeout)
        let app = ax.application(pid: pid)
        try? ax.setTimeout(app, seconds: timeout)
        return CuHit.element(
            hit: found, app: app, x: point.x, y: point.y, front: front.focusedWindow(app),
            read: { node in
                batch.read(node, maxChildren: CuHit.maxChildren, timeout: timeout).map {
                    CuHit.Read(role: $0.role, frame: $0.frame, children: $0.children)
                }
            },
            actions: { node in (try? ax.actionNames(of: node)).flatMap { $0 } })
    }

    /// The hit element (`hit`, CuWiring's one hit-test) and its ancestors.
    static func chain(_ hit: AXNode?, actions: (AXNode) -> [String]?) -> [CuLink] {
        let nodes = hit.map { batch.chain(from: $0, depth: chainDepth, timeout: timeout) } ?? []
        return nodes.map { node in
            let facts = batch.read(node, maxChildren: 0, timeout: timeout)
            let role = facts?.role ?? ""
            let inert = role == "AXGroup" && CuControl.passes(node, role, { _ in facts?.label }, actions)
            return CuLink(
                node: node, role: facts?.role, label: facts?.label, inert: inert, frame: facts?.frame)
        }
    }

    /// The judged element re-read when it still exists, then its window's same-role, same-label elements near
    /// its frame, each with fresh facts (`read`: the hit facts, so site, window and container are the same reads).
    static func candidates(_ pid: Int32, _ judged: CuElement, read: (AXNode) -> CuElement) -> [CuElement] {
        var out: [CuElement] = []
        if let node = judged.node, batch.read(node, maxChildren: 0, timeout: timeout) != nil {
            out.append(read(node))
        }
        guard let window = judged.window, let role = judged.role, let label = judged.label, !label.isEmpty,
            let frame = judged.frame
        else { return out }
        let start = DispatchTime.now().uptimeNanoseconds
        let found = CuTwinSearch.find(
            window: window, role: role, label: label, region: CuTwinSearch.region(around: frame),
            read: { batch.read($0, maxChildren: CuTwinSearch.maxChildren, timeout: timeout) },
            elapsedMs: { Int((DispatchTime.now().uptimeNanoseconds - start) / 1_000_000) })
        for node in found where node != judged.node { out.append(read(node)) }
        return out
    }

    /// ADR 0082: the app's focused window, breadth first, at most `treeNodes` batched reads: whether a web area
    /// is there and how many elements were seen (the settle poll of `CuWebFlag`).
    static let treeNodes = 300
    static func webTree(_ pid: Int32, ax: RealAXPressBackend) -> CuWebFlag.Tree {
        let app = ax.application(pid: pid)
        try? ax.setTimeout(app, seconds: timeout)
        guard let window = (try? ax.linked(app, .focusedWindow)).flatMap({ $0 }) else {
            return CuWebFlag.Tree(hasPage: false, count: 0)
        }
        var queue = [window]
        var head = 0
        var hasPage = false
        while head < queue.count, head < treeNodes {
            let at = queue[head]
            head += 1
            guard let facts = batch.read(at, maxChildren: 64, timeout: timeout) else { continue }
            if facts.role == "AXWebArea" { hasPage = true }
            queue.append(contentsOf: facts.children.prefix(max(0, treeNodes - queue.count)))
        }
        return CuWebFlag.Tree(hasPage: hasPage, count: head)
    }
}
