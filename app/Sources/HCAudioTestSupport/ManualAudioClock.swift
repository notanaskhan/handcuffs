import Foundation

/// A manual `Clock` for listening tests: time moves only when a test advances it, and a sleeper wakes only
/// when the clock reaches its deadline (unlike a clock whose `sleep` jumps time forward).
public final class ManualAudioClock: Clock, @unchecked Sendable {
    public struct Instant: InstantProtocol {
        public let offset: Duration

        public func advanced(by duration: Duration) -> Instant { Instant(offset: offset + duration) }
        public func duration(to other: Instant) -> Duration { other.offset - offset }
        public static func < (lhs: Instant, rhs: Instant) -> Bool { lhs.offset < rhs.offset }
    }

    private struct Sleeper {
        let deadline: Instant
        let wake: CheckedContinuation<Void, Never>
    }

    private let lock = NSLock()
    private var current = Instant(offset: .zero)
    private var sleepers: [Sleeper] = []

    public init() {}

    public var now: Instant { lock.withLock { current } }
    public var minimumResolution: Duration { .nanoseconds(1) }

    /// The clock reading in nanoseconds, for the envelope's `ts_ns` in tests.
    public var nowNs: Int64 {
        let parts = now.offset.components
        return parts.seconds * 1_000_000_000 + parts.attoseconds / 1_000_000_000
    }

    /// How many tasks are asleep on this clock.
    public var sleeping: Int { lock.withLock { sleepers.count } }

    public func advance(by duration: Duration) {
        let due: [Sleeper] = lock.withLock {
            current = current.advanced(by: duration)
            let due = sleepers.filter { !(current < $0.deadline) }
            sleepers.removeAll { !(current < $0.deadline) }
            return due
        }
        for sleeper in due { sleeper.wake.resume() }
    }

    public func sleep(until deadline: Instant, tolerance: Duration?) async throws {
        await withCheckedContinuation { (wake: CheckedContinuation<Void, Never>) in
            let ready: Bool = lock.withLock {
                if !(current < deadline) { return true }
                sleepers.append(Sleeper(deadline: deadline, wake: wake))
                return false
            }
            if ready { wake.resume() }
        }
    }
}
