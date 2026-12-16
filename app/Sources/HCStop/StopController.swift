import Foundation

/// Wires tap → `DoubleEscDetector` → `StopLatch`, and reports to its owner.
///
/// - The latch is set synchronously in the tap callback; `onStop` then runs asynchronously on a
///   private queue, so a slow `onStop` never blocks the tap thread. HCClient (F029) sends the wire
///   `stop` from `onStop`; releasing held keys is F032.
/// - `onStop` runs exactly once, for whichever trigger set the latch.
/// - Health: after every re-enable `isEnabled` is checked, and `checkHealth()` runs on the injected
///   timer (default every 1 s; F035 calls it too). A tap that stays disabled reports `onTapLost`
///   once. Losing the tap never clears the latch.
/// - Known limit: under Secure Event Input the tap sees no keys (see `TapBackend.swift`).
public final class StopController: @unchecked Sendable {
    public let latch: StopLatch

    private let backend: TapBackend
    private let timer: HealthTimer
    private let healthInterval: TimeInterval
    private let callbacks = DispatchQueue(label: "handcuffs.stop.callbacks")
    private let onStop: @Sendable (StopReason) -> Void
    private let onTapLost: @Sendable () -> Void

    private let lock = NSLock()
    private var detector: DoubleEscDetector
    private var handle: TapHandle?
    private var lostReported = false

    public init(
        backend: TapBackend, latch: StopLatch = StopLatch(),
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        timer: HealthTimer = DispatchHealthTimer(), healthInterval: TimeInterval = 1.0,
        onStop: @escaping @Sendable (StopReason) -> Void, onTapLost: @escaping @Sendable () -> Void
    ) {
        self.backend = backend
        self.latch = latch
        self.timer = timer
        self.healthInterval = healthInterval
        self.onStop = onStop
        self.onTapLost = onTapLost
        self.detector = DoubleEscDetector(clock: clock)
    }

    /// Creates the listen-only tap and starts the health timer.
    /// Throws `StopError.tapUnavailable` without listen access or when the tap cannot be created.
    public func start() throws {
        guard backend.preflightListenAccess() else { throw StopError.tapUnavailable }
        let created: TapHandle
        do {
            created = try backend.createKeyDownTap(options: .listenOnlyKeyDown) { [weak self] event in
                self?.handle(event)
            }
        } catch {
            throw StopError.tapUnavailable
        }
        lock.withLock {
            handle = created
            lostReported = false
        }
        timer.start(every: healthInterval) { [weak self] in
            self?.checkHealth()
        }
    }

    /// True while the tap exists and is enabled. Reports `onTapLost` (once) otherwise.
    @discardableResult
    public func checkHealth() -> Bool {
        guard let current = lock.withLock({ handle }) else { return false }
        if backend.isEnabled(current) { return true }
        reportLost()
        return false
    }

    /// Stops from outside the tap (e.g. the menu-bar Stop). Same latch and `onStop` path.
    public func triggerStop(reason: StopReason) {
        guard latch.trigger(reason: reason) else { return }
        let onStop = onStop
        callbacks.async { onStop(reason) }
    }

    /// Cancels the timer and invalidates the tap (ending its run-loop thread). Keeps the latch.
    public func shutdown() {
        timer.cancel()
        let current = lock.withLock {
            defer { handle = nil }
            return handle
        }
        if let current { backend.invalidate(current) }
    }

    /// Runs on the tap thread: decide, set the latch, hand off. Never blocks.
    private func handle(_ event: TapEvent) {
        switch event {
        case .keyDown(let key):
            let fired = lock.withLock { handle != nil && detector.observe(key) }
            if fired { triggerStop(reason: .doubleEsc) }
        case .disabled:
            guard let current = lock.withLock({ handle }) else { return }
            backend.enable(current)
            if !backend.isEnabled(current) { reportLost() }
        }
    }

    private func reportLost() {
        let first = lock.withLock {
            defer { lostReported = true }
            return !lostReported
        }
        guard first else { return }
        let onTapLost = onTapLost
        callbacks.async { onTapLost() }
    }
}

/// The default health timer: a `DispatchSourceTimer` on a utility queue.
public final class DispatchHealthTimer: HealthTimer, @unchecked Sendable {
    private let lock = NSLock()
    private var source: DispatchSourceTimer?

    public init() {}

    public func start(every interval: TimeInterval, _ tick: @escaping @Sendable () -> Void) {
        let timer = DispatchSource.makeTimerSource(queue: .global(qos: .utility))
        timer.schedule(deadline: .now() + interval, repeating: interval)
        timer.setEventHandler(handler: tick)
        lock.withLock {
            source?.cancel()
            source = timer
        }
        timer.resume()
    }

    public func cancel() {
        lock.withLock {
            source?.cancel()
            source = nil
        }
    }
}
