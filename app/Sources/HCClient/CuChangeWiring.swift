import Foundation
import HCAccess

/// ADR 0082: the real change snapshot behind `CuWorld.snapshot`. Built only by `CuWiring`; compiled, never run
/// by tests. Read-only: the app's focused window and focused element, then the window's first
/// `CuChange.nodes` elements breadth first, one batched read each (`RealAXBatchRead`, never a value).
enum CuChangeWiring {
    static let timeout = 0.1

    static func snapshot(pid: Int32, front: Int32?) -> CuSnapshot? {
        let ax = RealAXPressBackend()
        let batch = CuIdentityWiring.batch
        let app = ax.application(pid: pid)
        try? ax.setTimeout(app, seconds: timeout)
        guard let window = (try? ax.linked(app, .focusedWindow)).flatMap({ $0 }) else { return nil }
        let focus = (try? ax.focusedElement(of: app)).flatMap { $0 }
        var hasher = Hasher()
        var queue = [window]
        var head = 0
        var title: String?
        while head < queue.count, head < CuChange.nodes {
            let at = queue[head]
            head += 1
            guard let facts = batch.read(at, maxChildren: 64, timeout: timeout) else { continue }
            if head == 1 { title = facts.label }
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
        guard head > 0 else { return nil }
        return CuSnapshot(
            front: front, title: title, focus: focus?.hashValue, count: head, digest: hasher.finalize())
    }
}
