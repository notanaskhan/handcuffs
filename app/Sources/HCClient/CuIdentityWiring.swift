import Foundation
import HCAccess
import HCInput

/// click-identity (ADR 0082): the real reads behind `CuWorld.chain` and `CuWorld.candidates`. Built only by
/// `CuWiring`; compiled, never run by tests. Read-only AX (hit-test, parent links, batched attribute reads).
enum CuIdentityWiring {
    static let timeout = 0.1
    static let chainDepth = 12
    static let batch = RealAXBatchRead()

    static let chain: @Sendable (Int32, InputPoint) -> [AXNode] = { pid, point in
        batch.chain(pid: pid, x: point.x, y: point.y, depth: chainDepth, timeout: timeout)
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
}
