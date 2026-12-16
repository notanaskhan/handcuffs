import Foundation

/// Stub: implemented in the next commit.
public final class StopController: @unchecked Sendable {
    public let latch: StopLatch

    public init(
        backend: TapBackend, latch: StopLatch = StopLatch(),
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        timer: HealthTimer, healthInterval: TimeInterval = 1.0,
        onStop: @escaping @Sendable (StopReason) -> Void, onTapLost: @escaping @Sendable () -> Void
    ) {
        self.latch = latch
    }

    public func start() throws {}
    @discardableResult public func checkHealth() -> Bool { true }
    public func triggerStop(reason: StopReason) {}
    public func shutdown() {}
}
