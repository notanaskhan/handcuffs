import Foundation
import HCAccess

/// pointer-click (ADR 0071): the selection write over the fake tree.
extension FakeAXBackend: AXSelectBackend {
    public func select(_ node: AXNode) throws {
        guard let handle = node.handle(as: Handle.self) else { throw AXBackendError(code: -25202) }
        selects.append(handle.index)
        if selectWorks { update(handle.index) { $0.selected = true } }
    }
}
