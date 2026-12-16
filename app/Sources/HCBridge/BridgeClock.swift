/// Time source for the bridge's timers (connect backoff, hello timeout, heartbeats). Injected so tests
/// drive time by hand. `now` is the time since the clock's own origin.
public protocol BridgeClock: Sendable {
    var now: Duration { get }
    /// Returns at or after `deadline`, or early if the task is cancelled.
    func sleep(until deadline: Duration) async
}

/// The production clock: `ContinuousClock` (keeps counting while the Mac sleeps).
public struct ContinuousBridgeClock: BridgeClock {
    private let origin: ContinuousClock.Instant

    public init() {
        origin = ContinuousClock.now
    }

    public var now: Duration { ContinuousClock.now - origin }

    public func sleep(until deadline: Duration) async {
        try? await Task.sleep(until: origin + deadline, clock: .continuous)
    }
}
