import Foundation
import HCProtocol

public enum StopReason: String, Equatable, Sendable {
    case doubleEsc = "double_esc"
    /// A stop from outside the tap (the menu-bar Stop, F032/F035).
    case manual
}

/// Once triggered, every act is refused with `.stopped` until a new session clears it.
///
/// Thread-safe (one lock). Every act path calls `checkAct()` before acting, including acts that were
/// already queued (F049). The tap callback sets the latch synchronously, before `onStop` runs.
public final class StopLatch: @unchecked Sendable {
    private let lock = NSLock()
    private var stoppedBy: StopReason?

    public init() {}

    /// Sets the latch. Idempotent: returns true only for the call that set it.
    @discardableResult
    public func trigger(reason: StopReason) -> Bool {
        lock.withLock {
            guard stoppedBy == nil else { return false }
            stoppedBy = reason
            return true
        }
    }

    public var isStopped: Bool { lock.withLock { stoppedBy != nil } }

    /// What set the latch, if anything.
    public var reason: StopReason? { lock.withLock { stoppedBy } }

    /// `.stopped` once triggered, else nil.
    public func checkAct() -> RefusalReason? {
        isStopped ? .stopped : nil
    }

    /// Clears the latch. Only a new session may call this (F029/F036), and it never re-arms Live.
    /// No act path calls it; a static scan checks it is referenced only here and in tests.
    public func reset() {
        lock.withLock { stoppedBy = nil }
    }
}
