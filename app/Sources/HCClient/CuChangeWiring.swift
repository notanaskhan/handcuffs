import Foundation
import HCAccess

/// ADR 0082: the real change snapshot behind `CuWorld.snapshot`. Built only by `CuWiring`; compiled, never run
/// by tests. Read-only: the app's focused window and focused element, the window's first `CuChange.nodes`
/// elements breadth first, and (security pass MEDIUM) when a web area is among them, the first
/// `CuChange.nodes` elements of the page itself, so an in-page change is seen past the browser's chrome. One
/// batched read each (`RealAXBatchRead`, never a value). The whole read is bounded by `budgetMs`: past it the
/// snapshot is unreadable (nil), never a partial one that would read as a change.
enum CuChangeWiring {
    static let timeout = 0.05
    static let budgetMs = 150

    static func snapshot(pid: Int32, front: Int32?, ax: RealAXPressBackend) -> CuSnapshot? {
        let start = DispatchTime.now().uptimeNanoseconds
        let late = { Int((DispatchTime.now().uptimeNanoseconds - start) / 1_000_000) > budgetMs }
        let app = ax.application(pid: pid)
        try? ax.setTimeout(app, seconds: timeout)
        guard let window = (try? ax.linked(app, .focusedWindow)).flatMap({ $0 }) else { return nil }
        let focus = (try? ax.focusedElement(of: app)).flatMap { $0 }
        var hasher = Hasher()
        guard let outer = walk(window, &hasher, late) else { return nil }
        var count = outer.count
        if let page = outer.page {
            guard let inner = walk(page, &hasher, late) else { return nil }
            count += inner.count
        }
        return CuSnapshot(
            front: front, title: outer.title, focus: focus?.hashValue, count: count,
            digest: hasher.finalize(),
            caret: caret(pid: pid))
    }

    /// The focused element's selected range and character count (`CuSnapshot.caret`); never a secure one.
    static func caret(pid: Int32) -> String? {
        let ax = CuIdentityWiring.front
        guard let node = ax.focused(ax.application(pid: pid)) else { return nil }
        let r = ax.read(node)
        guard r.status == .ok, !r.secure,
            let range = ax.attribute(node, "AXSelectedTextRange", max: 40)
        else { return nil }
        return range + "/" + (ax.attribute(node, "AXNumberOfCharacters", max: 12) ?? "")
    }

    /// Hashes the first `CuChange.nodes` elements under `root`; nil when over budget or nothing was read.
    static func walk(_ root: AXNode, _ hasher: inout Hasher, _ late: () -> Bool)
        -> (count: Int, title: String?, page: AXNode?)?
    {
        let batch = CuIdentityWiring.batch
        var queue = [root]
        var head = 0
        var title: String?
        var page: AXNode?
        while head < queue.count, head < CuChange.nodes {
            if late() { return nil }
            let at = queue[head]
            head += 1
            guard let facts = batch.read(at, maxChildren: 64, timeout: timeout) else { continue }
            if head == 1 { title = facts.label }
            if page == nil, at != root, facts.role == "AXWebArea" { page = at }
            hasher.combine(facts.role)
            hasher.combine(facts.label)
            hasher.combine(facts.characters)
            hasher.combine(facts.children.count)
            if let f = facts.frame, CuIdentity.usable(f) {
                hasher.combine(Int(f.x))
                hasher.combine(Int(f.y))
                hasher.combine(Int(f.width))
                hasher.combine(Int(f.height))
            }
            queue.append(contentsOf: facts.children.prefix(max(0, CuChange.nodes - queue.count)))
        }
        return head > 0 ? (head, title, page) : nil
    }
}
