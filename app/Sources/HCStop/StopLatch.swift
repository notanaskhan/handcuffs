import Foundation
import HCProtocol

public enum StopReason: String, Equatable, Sendable {
    case doubleEsc = "double_esc"
    /// A stop from outside the tap (the menu-bar Stop, F032/F035).
    case manual
    // F033: the other ways a session ends. Raw values are local log codes, never wire values.
    /// The brain connection ended (EOF, socket error, framing, bad lines, backlog, overflow).
    case peerLost = "peer_lost"
    /// No brain heartbeat for 1 s (two missed).
    case heartbeatMissed = "heartbeat_missed"
    /// A message handler (the act path) threw.
    case error
    /// SIGTERM, SIGINT or SIGHUP.
    case signal
    /// The brain sent `stopped` without our own `stop` in flight.
    case brainStopped = "brain_stopped"
    /// Any other client exit.
    case exit
    /// F035: the stop tap stopped working (or Secure Event Input blinded it) while Live.
    case tapLost = "tap_lost"
    /// F049 (ADR 0033): the Mac slept (or woke) while Live; tickets use uptime, which stops in sleep.
    case sleep
    /// F069 (ADR 0049): a `quit` Apple Event reached the overlay's app delegate (told to the brain as `signal`).
    case quitEvent = "quit_event"
}

/// Once triggered, every act is refused with `.stopped` until a new session clears it.
///
/// Thread-safe (one lock). Every act path calls `checkAct()` before acting, including acts that were
/// already queued (F049). The tap callback sets the latch synchronously, before `onStop` runs.
public final class StopLatch: @unchecked Sendable {
    private let lock = NSLock()
    private var stoppedBy: StopReason?
    /// F069 (contract Rev 2.1 § R2.1.3): run once, by the caller that set the latch, after the lock is
    /// released. They may run inside the stop tap's callback, so they must never block.
    private var observers: [@Sendable (StopReason) -> Void] = []

    public init() {}

    /// Sets the latch. Idempotent: returns true only for the call that set it. That call then runs the
    /// trigger observers, outside the lock (an observer may read the latch).
    @discardableResult
    public func trigger(reason: StopReason) -> Bool {
        let won: [@Sendable (StopReason) -> Void]? = lock.withLock {
            guard stoppedBy == nil else { return nil }
            stoppedBy = reason
            return observers
        }
        guard let won else { return false }
        for observer in won { observer(reason) }
        return true
    }

    /// F069: adds an observer for the one trigger (the overlay's hide). Register before anything can
    /// trigger (before the stop tap starts and the signal handlers are installed).
    public func onTrigger(_ observer: @escaping @Sendable (StopReason) -> Void) {
        lock.withLock { observers.append(observer) }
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
