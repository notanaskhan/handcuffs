import Foundation
import HCProtocol

public enum StopReason: String, Equatable, Sendable {
    case doubleEsc = "double_esc"
    case manual
}

/// Stub: implemented in the next commit.
public final class StopLatch: @unchecked Sendable {
    public init() {}
    @discardableResult public func trigger(reason: StopReason) -> Bool { false }
    public var isStopped: Bool { false }
    public var reason: StopReason? { nil }
    public func checkAct() -> RefusalReason? { nil }
    public func reset() {}
}
