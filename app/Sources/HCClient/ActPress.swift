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
    /// The one AXPress call.
    public var press: @Sendable (AXNode) -> PressCode

    public init(backend: @escaping @Sendable () -> any AXPressBackend, nowNs: @escaping @Sendable () -> Int64) {
        available = true
        ownerPID = { backend().ownerPID(of: $0) }
        setTimeout = { node, seconds in try? backend().setTimeout(node, seconds: seconds) }
        snapshot = { target, pid, withActions, isCancelled in
            ReadBack.take(
                target, pid: pid, backend: backend(), withActions: withActions, nowNs: nowNs,
                isCancelled: isCancelled)
        }
        press = { backend().press($0) }
    }

    private init() {
        available = false
        ownerPID = { _ in nil }
        setTimeout = { _, _ in }
        snapshot = { _, _, _, _ in ReadBack.Snapshot() }
        press = { _ in .actionUnsupported }
    }

    /// No press backend: every press answers `failed/unsupported` before any call.
    public static let unavailable = ActPressIO()
}

/// F057 (docs/sprints/F057.md § 2 and § 14, ADR 0040): `press` on the target ladder row 14 re-verified, and only
/// that node. Pre-press checks on a fresh snapshot S0 (P1–P8, a stop or disarm winning over each), the press
/// timeout, Live and the effect gate, then exactly one AXPress (never retried, never a coordinate click, a key
/// or a mouse event), the timeout set back, and the read-back: S1 at once, S2 at 8 ms, S3 at 55 ms after the
/// press. Any change against S0 is `verified`; a `success` press with three complete unchanged snapshots is
/// `failed/no_effect`; everything else is `unverifiable`. The AX return code alone never verifies.
struct ActPress {
    static let pressRoles: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXLink", "AXDisclosureTriangle",
    ]
    /// Window controls are never pressed (coordinator decision, Rev 2 § 14.6).
    static let windowControls: Set<String> = [
        "AXCloseButton", "AXFullScreenButton", "AXZoomButton", "AXMinimizeButton",
    ]
    static let action = "AXPress"
    static let pressTimeoutS = 0.5
    static let settleMs = 8
    static let finalSettleMs = 55

    typealias Outcome = ActExecutor.Outcome

    let executor: ActExecutor

    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    /// F057 red stub: answers `failed/unsupported` until the executor lands.
    func run(_ passed: ActChecks.Passed) -> Outcome { .failed(.unsupported) }
}
