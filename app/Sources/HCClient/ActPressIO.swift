import Foundation
import HCAccess
import HCProtocol

/// F057: the press seam the executor uses (closures over an `AXPressBackend`). Built from the real backend only
/// in `ActWiring` (G2, G-P6); tests build it over `FakeAXBackend`.
public struct ActPressIO: Sendable {
    public var available: Bool
    /// `AXUIElementGetPid` of the element (no IPC).
    public var ownerPID: @Sendable (AXNode) -> Int32?
    /// The element reference's messaging timeout (a local call).
    public var setTimeout: @Sendable (AXNode, Double) -> Void
    /// `ReadBack.take(target, pid:, withActions:, isCancelled:)`.
    public var snapshot: @Sendable (AXNode, Int32, Bool, @escaping () -> Bool) -> ReadBack.Snapshot
    /// The one AX action call (AXPress, or the ladder's AXShowMenu / AXPick).
    public var press: @Sendable (AXNode, AXActName) -> PressCode
    /// pointer-click ladder (ADR 0071): an element's `kAXParent` (nil at the top or unreadable).
    public var parent: @Sendable (AXNode) -> AXNode?
    /// `kAXSelectedAttribute` is settable on the element.
    public var canSelect: @Sendable (AXNode) -> Bool
    /// `kAXSelectedAttribute` as read now (nil when unreadable).
    public var isSelected: @Sendable (AXNode) -> Bool?
    /// The one selection write (`kAXSelectedAttribute = true`); `.failed` without a select backend.
    public var select: @Sendable (AXNode) -> ActEdit.Write

    public init(
        backend: @escaping @Sendable () -> any AXPressBackend, nowNs: @escaping @Sendable () -> Int64,
        selector: (@Sendable () -> any AXSelectBackend)? = nil
    ) {
        available = true
        parent = { node in
            guard let up = (try? backend().linked(node, .parent)).flatMap({ $0 }) else { return nil }
            try? backend().setTimeout(up, seconds: WalkLimits.defaultCallTimeout)  // never the 6 s default
            return up
        }
        canSelect = { node in (try? backend().isSettable(node, .selected)) ?? false }
        isSelected = { node in
            if case .bool(let on)? = try? backend().attribute(node, .selected, maxScalars: 0) { return on }
            return nil
        }
        select = { node in
            guard let selector else { return .failed }
            do {
                try selector().select(node)
                return .written
            } catch let error as AXBackendError where error.isTimeout {
                return .timedOut
            } catch {
                return .failed
            }
        }
        ownerPID = { backend().ownerPID(of: $0) }
        setTimeout = { node, seconds in try? backend().setTimeout(node, seconds: seconds) }
        snapshot = { target, pid, withActions, isCancelled in
            ReadBack.take(
                target, pid: pid, backend: backend(), withActions: withActions, nowNs: nowNs,
                isCancelled: isCancelled)
        }
        press = { backend().press($0, $1) }
    }

    private init() {
        available = false
        parent = { _ in nil }
        canSelect = { _ in false }
        isSelected = { _ in nil }
        select = { _ in .failed }
        ownerPID = { _ in nil }
        setTimeout = { _, _ in }
        snapshot = { _, _, _, _ in ReadBack.Snapshot() }
        press = { _, _ in .actionUnsupported }
    }

    /// No press backend: every press answers `failed/unsupported` before any call.
    public static let unavailable = ActPressIO()
}
