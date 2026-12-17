import Foundation

/// Scheduled changes at fake times (F052): each action runs once, in order, when `apply()` finds the clock at
/// or past its time. Tests call `apply()` from the engine's `pause`, so the world changes as fake time moves.
public final class ReachTimeline: @unchecked Sendable {
    private let clock: ManualReachClock
    private let lock = NSLock()
    private var pending: [(at: Duration, action: () -> Void)] = []

    public init(clock: ManualReachClock) {
        self.clock = clock
    }

    public func at(_ time: Duration, _ action: @escaping () -> Void) {
        lock.withLock {
            pending.append((time, action))
            pending.sort { $0.at < $1.at }
        }
    }

    /// Runs every action that is due, outside the lock.
    public func apply() {
        let now = clock.elapsed
        let due: [() -> Void] = lock.withLock {
            let ready = pending.prefix { $0.at <= now }.map(\.action)
            pending.removeFirst(ready.count)
            return ready
        }
        for action in due { action() }
    }

    /// Advances the clock by `step`, then applies what's due: the tests' `pause`.
    public func pause(_ step: Duration) {
        clock.advance(by: step)
        apply()
    }
}
