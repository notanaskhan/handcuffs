import Foundation

/// Wires tap → `DoubleEscDetector` → `StopLatch`, and reports to its owner.
///
/// - The latch is set synchronously in the tap callback; `onStop` then runs asynchronously on its
///   own serial queue (user-interactive QoS), so a slow `onStop` never blocks the tap thread and a
///   slow `onTapLost` (on a separate queue) never delays `onStop`. HCClient (F029) sends the wire
///   `stop` from `onStop`; releasing held keys is F032.
/// - `onStop` runs exactly once, for whichever trigger set the latch.
/// - Health: after every re-enable `isEnabled` is checked, and `checkHealth()` runs on the injected
///   timer (default every 1 s; F035 calls it too). A tap that stays disabled reports `onTapLost`
///   once per loss; a tap seen enabled again by `checkHealth()` can be reported lost again.
///   Losing the tap never clears the latch.
/// - `start()` is idempotent: a second call while started is a no-op.
/// - Lifetime: the tap and timer hold the controller weakly, so the owner must keep a strong
///   reference for the whole session. Releasing it shuts the tap down (`deinit`).
/// - Known limit: under Secure Event Input the tap sees no keys (see `TapBackend.swift`).
public final class StopController: @unchecked Sendable {
    public let latch: StopLatch

    private let backend: TapBackend
    private let timer: HealthTimer
    private let healthInterval: TimeInterval
    private let stopQueue = DispatchQueue(label: "handcuffs.stop.onStop", qos: .userInteractive)
    private let lostQueue = DispatchQueue(label: "handcuffs.stop.onTapLost", qos: .utility)
    private let onStop: @Sendable (StopReason) -> Void
    private let onTapLost: @Sendable () -> Void

    /// F053: this process's pid; events it posted itself never count as user input.
    private let ownPID: Int64

    private let lock = NSLock()
    /// F053: called on the tap thread for every user key down (not auto-repeat) and mouse down whose source
    /// isn't this process. It must not block (the client's `HoldSlot.noteTakeover` takes one Mutex).
    private var userInput: (@Sendable () -> Void)?
    /// Tap to start (ADR 0068): called on the tap thread for every user Esc key down (not auto-repeat, not ours),
    /// after the double-Esc decision. It must not block (the client's voice hops to its own queue).
    private var escape: (@Sendable () -> Void)?
    /// vision-p2 (ADR 0076): called on the tap thread for every user key down (auto-repeat included), mouse
    /// down, move, drag and scroll whose source isn't this process (nor marked ours). Must not block.
    private var activity: (@Sendable (UserInputKind) -> Void)?
    private var modifier: (@Sendable (UInt16, Bool, Bool) -> Void)?
    private var detector: DoubleEscDetector
    private var handle: TapHandle?
    private var lostReported = false
    private var started = false

    public init(
        backend: TapBackend, latch: StopLatch = StopLatch(),
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        timer: HealthTimer = DispatchHealthTimer(), healthInterval: TimeInterval = 1.0,
        onStop: @escaping @Sendable (StopReason) -> Void, onTapLost: @escaping @Sendable () -> Void,
        ownPID: Int64 = Int64(getpid())
    ) {
        self.ownPID = ownPID
        self.backend = backend
        self.latch = latch
        self.timer = timer
        self.healthInterval = healthInterval
        self.onStop = onStop
        self.onTapLost = onTapLost
        self.detector = DoubleEscDetector(clock: clock)
    }

    deinit {
        shutdown()
    }

    /// Creates the listen-only tap and starts the health timer. A second call while started is a
    /// no-op. Throws `StopError.tapUnavailable` without listen access or when the tap cannot be
    /// created; a later `start()` may then try again.
    public func start() throws {
        let first = lock.withLock {
            defer { started = true }
            return !started
        }
        guard first else { return }
        let created: TapHandle
        do {
            guard backend.preflightListenAccess() else { throw StopError.tapUnavailable }
            created = try backend.createKeyDownTap(options: .listenOnlyKeyDown) { [weak self] event in
                self?.handle(event)
            }
        } catch {
            lock.withLock { started = false }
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
        if backend.isEnabled(current) {
            lock.withLock { lostReported = false }
            return true
        }
        reportLost()
        return false
    }

    /// F035: one re-enable attempt (a health poll's retry): enables the tap, then reads it back. False with
    /// no tap, or when it still reads disabled (a dead run-loop thread can't be revived). Never touches the
    /// latch. A re-enable that takes clears the "loss reported" mark, like `checkHealth()`.
    public func reenable() -> Bool {
        guard let current = lock.withLock({ handle }) else { return false }
        backend.enable(current)
        guard backend.isEnabled(current) else { return false }
        lock.withLock { lostReported = false }
        return true
    }

    /// Stops from outside the tap (e.g. the menu-bar Stop). Same latch and `onStop` path.
    public func triggerStop(reason: StopReason) {
        guard latch.trigger(reason: reason) else { return }
        let onStop = onStop
        stopQueue.async { onStop(reason) }
    }

    /// Cancels the timer and invalidates the tap (ending its run-loop thread). Keeps the latch.
    public func shutdown() {
        timer.cancel()
        let current = lock.withLock {
            defer {
                handle = nil
                started = false
            }
            return handle
        }
        if let current { backend.invalidate(current) }
    }

    /// F053: the takeover hook (set once by the client, before or after `start()`).
    public var onUserInput: (@Sendable () -> Void)? {
        get { lock.withLock { userInput } }
        set { lock.withLock { userInput = newValue } }
    }

    /// vision-p2 (ADR 0076): the computer-use yield hook (set once by the client). It never affects the stop.
    public var onActivity: (@Sendable (UserInputKind) -> Void)? {
        get { lock.withLock { activity } }
        set { lock.withLock { activity = newValue } }
    }

    /// fix-actions: every modifier change (keycode, down, ours: our marked event), for the hands check.
    public var onModifier: (@Sendable (UInt16, Bool, Bool) -> Void)? {
        get { lock.withLock { modifier } }
        set { lock.withLock { modifier = newValue } }
    }

    /// Tap to start: the Esc hook (set once by the client). It never affects the stop.
    public var onEscape: (@Sendable () -> Void)? {
        get { lock.withLock { escape } }
        set { lock.withLock { escape = newValue } }
    }

    /// Runs on the tap thread: decide, set the latch, hand off. Never blocks.
    private func handle(_ event: TapEvent) {
        switch event {
        case .keyDown(let key):
            let fired = lock.withLock { handle != nil && detector.observe(key) }
            if fired { triggerStop(reason: .doubleEsc) }  // L2: the stop first, then the takeover hook
            if !key.autorepeat && key.sourcePID != ownPID {
                lock.withLock { userInput }?()
                if key.keycode == DoubleEscDetector.escKeycode { lock.withLock { escape }?() }
            }
            if key.sourcePID != ownPID { lock.withLock { activity }?(.key) }
        case .mouseDown(let source):
            if source != ownPID {
                lock.withLock { userInput }?()
                lock.withLock { activity }?(.mouse)
            }
        case .pointer(let source):
            if source != ownPID { lock.withLock { activity }?(.mouse) }
        case .modifier(let change):
            lock.withLock { modifier }?(change.keycode, change.down, change.sourcePID == ownPID)
            if change.down, change.sourcePID != ownPID { lock.withLock { activity }?(.key) }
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
        lostQueue.async { onTapLost() }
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
