import Foundation
import HCAccess

/// v1.29: one native map build reads each element once. A native window's controls are read by the walk,
/// then again for their labels, `near` and lists; an app's AX answers can take milliseconds each. Lives for
/// one build only (never across the wake's polls or the verifier's), so nothing it holds is stale.
final class MapReadCache: MapAX, @unchecked Sendable {
    let base: any MapAX
    private let lock = NSLock()
    private var reads: [AXNode: MapRead] = [:]
    private var kids: [AXNode: [AXNode]?] = [:]
    private var ups: [AXNode: AXNode?] = [:]

    init(_ base: any MapAX) { self.base = base }

    func read(_ node: AXNode) -> MapRead {
        if let known = lock.withLock({ reads[node] }) { return known }
        let r = base.read(node)
        if r.status == .ok { lock.withLock { reads[node] = r } }
        return r
    }

    func children(_ node: AXNode, max: Int) -> [AXNode]? {
        if let known = lock.withLock({ kids[node] }) { return known.map { Array($0.prefix(max)) } }
        let got = base.children(node, max: max)
        // only a full answer is kept (a later caller may ask for more)
        if let got, got.count < max { lock.withLock { kids[node] = got } }
        return got
    }

    func parent(_ node: AXNode) -> AXNode? {
        if let known = lock.withLock({ ups[node] }) { return known }
        let got = base.parent(node)
        lock.withLock { ups[node] = got }
        return got
    }

    func setGlobalTimeout(_ seconds: Double) { base.setGlobalTimeout(seconds) }
    func application(pid: Int32) -> AXNode { base.application(pid: pid) }
    func wake(_ app: AXNode) -> Bool { base.wake(app) }
    func focusedWindow(_ app: AXNode) -> AXNode? { base.focusedWindow(app) }
    func value(_ node: AXNode, max: Int) -> String? { base.value(node, max: max) }
    func actions(_ node: AXNode) -> [String]? { base.actions(node) }
    func search(_ root: AXNode, keys: [MapSearchKey], text: String?, visibleOnly: Bool, limit: Int)
        -> [AXNode]?
    {
        base.search(root, keys: keys, text: text, visibleOnly: visibleOnly, limit: limit)
    }
    func focused(_ app: AXNode) -> AXNode? { base.focused(app) }
    func loadingProgress(_ area: AXNode) -> Double? { base.loadingProgress(area) }
    func attribute(_ node: AXNode, _ name: String, max: Int) -> String? {
        base.attribute(node, name, max: max)
    }
    func busy(_ area: AXNode) -> Bool { base.busy(area) }
    func menuBar(_ app: AXNode) -> AXNode? { base.menuBar(app) }
    func count(_ node: AXNode, _ name: String) -> Int? { base.count(node, name) }
    func nodes(_ node: AXNode, _ name: String, max: Int) -> [AXNode]? { base.nodes(node, name, max: max) }
}
