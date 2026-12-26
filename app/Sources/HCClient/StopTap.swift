import Foundation
import HCProtocol
import HCStop

/// F035 (docs/sprints/F035.md, ADR 0020): the client's one stop tap and its health.
///
/// - `start()` creates the tap through `StopController` (listen-only key-down, F031): up to
///   `createAttempts` tries, `createRetryDelay` apart, before the hello. All fail → `absent` for the process.
///   Nothing ever calls `shutdown()` on the controller (F031 LOW: no shutdown racing a start).
/// - `health()` polls, in order: never created → absent; listen access (preflight) gone → unhealthy;
///   `checkHealth()`; if it reads disabled, one
///   `reenable()` per poll, at most `maxFailedReenables` failed polls in a row, then given up for good
///   (unhealthy, no more enables); then Secure Event Input → unhealthy; else ok. The heartbeat (every 500 ms),
///   StopController's 1 s timer (through `onTapLost`) and `armRefusal()` all poll.
/// - While Live, the first poll that isn't ok calls `endLive` (once per process; `SessionGuard.stop(.tapLost)`
///   in the client). Rehearsal only reports.
/// - Thread-safe: one lock around each poll (StopController never calls back into the monitor synchronously),
///   and `endLive` runs after the lock is released.
public final class StopTapMonitor: @unchecked Sendable {
    public static let createAttempts = 3
    public static let createRetryDelay: TimeInterval = 0.1
    public static let maxFailedReenables = 3
    /// The test off switch: `HC_STOP_TAP=off` makes the tap absent (fails closed: Live refused). The brain
    /// never passes it to the client (`CLIENT_ENV_KEEP`).
    static let offVariable = "HC_STOP_TAP"

    private let controller: StopController?
    private let latch: StopLatch
    private let onStop: @Sendable (StopReason) -> Void
    private let manualQueue = DispatchQueue(label: "handcuffs.stop.manual", qos: .userInteractive)
    private let access: AccessRecorder?
    private let endLive: @Sendable () -> Void
    private let isLive: @Sendable () -> Bool
    private let secureInput: @Sendable () -> Bool
    private let pause: @Sendable (TimeInterval) -> Void
    private let lock = NSLock()
    private var started = false
    private var absentCause: StopTapCause = .createFailed
    private var created = false
    private var failedReenables = 0
    private var givenUp = false
    private var endedLive = false

    /// `backend` nil is the off switch. `onStop` is StopController's `onStop` (the client passes
    /// `StopRelease.handler(..., acknowledge: { sessionGuard.latched($0) })`).
    public init(
        backend: TapBackend?, latch: StopLatch, onStop: @escaping @Sendable (StopReason) -> Void,
        endLive: @escaping @Sendable () -> Void, isLive: @escaping @Sendable () -> Bool,
        secureInput: @escaping @Sendable () -> Bool,
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        timer: HealthTimer = DispatchHealthTimer(),
        pause: @escaping @Sendable (TimeInterval) -> Void = { Thread.sleep(forTimeInterval: $0) }
    ) {
        self.latch = latch
        self.onStop = onStop
        self.endLive = endLive
        self.isLive = isLive
        self.secureInput = secureInput
        self.pause = pause
        let relay = LostRelay()
        let access = backend.map(AccessRecorder.init)
        self.access = access
        controller = access.map {
            StopController(
                backend: $0, latch: latch, clock: clock, timer: timer, onStop: onStop,
                onTapLost: { relay.monitor?.tapLost() })
        }
        relay.monitor = self
    }

    /// F053: the takeover hook, forwarded to the controller's tap (no tap: nothing is watched, and the hold's
    /// other switch-away reads still apply).
    public var onUserInput: (@Sendable () -> Void)? {
        get { controller?.onUserInput }
        set { controller?.onUserInput = newValue }
    }

    /// vision-p2 (ADR 0076): every user key, click, move or scroll (not ours), for the computer-use yield.
    public var onActivity: (@Sendable (UserInputKind) -> Void)? {
        get { controller?.onActivity }
        set { controller?.onActivity = newValue }
    }

    /// fix-actions: every modifier change (keycode, down, ours), for the hands check (ScreenOwner).
    public var onModifier: (@Sendable (UInt16, Bool, Bool) -> Void)? {
        get { controller?.onModifier }
        set { controller?.onModifier = newValue }
    }

    /// Tap to start (ADR 0068): a user Esc, forwarded from the controller's tap (no tap: Esc cancels nothing; a
    /// second press of the voice key still ends listening).
    public var onEscape: (@Sendable () -> Void)? {
        get { controller?.onEscape }
        set { controller?.onEscape = newValue }
    }

    /// Whether the environment allows a real tap (anything but exactly `HC_STOP_TAP=off`).
    public static func enabled(environment: [String: String]) -> Bool {
        environment[offVariable] != "off"
    }

    /// Creates the tap, with the bounded retry. Once per process; a second call does nothing.
    public func start() {
        let first = lock.withLock {
            defer { started = true }
            return !started
        }
        guard first else { return }
        guard let controller else {
            lock.withLock { absentCause = .off }
            return
        }
        for attempt in 1...Self.createAttempts {
            if attempt > 1 { pause(Self.createRetryDelay) }
            do {
                try controller.start()
                lock.withLock { created = true }
                return
            } catch {
                let denied = access?.lastPreflight == false
                lock.withLock { absentCause = denied ? .noListenAccess : .createFailed }
            }
        }
    }

    /// F101 (ADR 0032): the menu-bar Stop, from the app's stop line. The gesture's own path with source
    /// `button`: with a tap, `StopController.triggerStop(.manual)` (same latch, same `onStop`, its queue);
    /// without one (`HC_STOP_TAP=off`, or the tap could not be created) the latch is set here and, if that was
    /// the first trigger, the same `onStop` runs on an equivalent `.userInteractive` serial queue. Either way:
    /// latch, release, `hc-client: stopped`, `SessionGuard.latched` (ends Live), wire `stop{button}`.
    public func manualStop() {
        if let controller {
            controller.triggerStop(reason: .manual)
            return
        }
        guard latch.trigger(reason: .manual) else { return }
        let onStop = onStop
        manualQueue.async { onStop(.manual) }
    }

    /// The current health (polls; may end Live, see the type's notes).
    public func health() -> StopTapHealth {
        // Security review LOW: `isLive` is read before the lock, so a closure that takes its own lock can
        // never order against a poller that holds it.
        let live = isLive()
        let (health, end) = lock.withLock { () -> (StopTapHealth, Bool) in
            let health = poll()
            let end = health != .ok && !endedLive && live
            if end { endedLive = true }
            return (health, end)
        }
        if end { endLive() }
        return health
    }

    /// The heartbeat's `tap`.
    public func state() -> TapState { health().wire }

    /// The hello's capabilities: `stop_tap` only while the tap is ok.
    public func capabilities() -> [ClientCapability] {
        state() == .ok ? [.stopTap] : []
    }

    /// Nil iff the tap is ok: F036 refuses to arm otherwise.
    public func armRefusal() -> StopTapRefusal? {
        Self.refusal(for: health())
    }

    /// StopController's `onTapLost` (on its own queue): poll now, so a loss during Live ends it at once.
    func tapLost() {
        _ = health()
    }

    /// Under `lock`.
    private func poll() -> StopTapHealth {
        guard let controller, created, let access else {
            return .absent(controller == nil ? .off : absentCause)
        }
        // Security review MEDIUM: Input Monitoring revoked mid-session. The tap may still read enabled while
        // it no longer receives keys. `CGPreflightListenEventAccess` only checks ("whether the current
        // process already has event listening access", CGEvent.h); it never prompts (that is
        // `CGRequestListenEventAccess`). No re-enable is spent on it.
        if !access.preflightListenAccess() { return .unhealthy(.noListenAccess) }
        if givenUp { return .unhealthy(.disabled) }
        if !controller.checkHealth() {
            failedReenables += 1
            if !controller.reenable() {
                if failedReenables >= Self.maxFailedReenables { givenUp = true }
                return .unhealthy(.disabled)
            }
        }
        failedReenables = 0
        return secureInput() ? .unhealthy(.secureInput) : .ok
    }

    /// The fixed refusal text for a health (nothing from the system in it).
    public static func refusal(for health: StopTapHealth) -> StopTapRefusal? {
        switch health {
        case .ok: nil
        case .absent(let cause): StopTapRefusal(cause: cause, message: absentText)
        case .unhealthy(.secureInput): StopTapRefusal(cause: .secureInput, message: secureText)
        case .unhealthy(.noListenAccess): StopTapRefusal(cause: .noListenAccess, message: absentText)
        case .unhealthy(let cause): StopTapRefusal(cause: cause, message: disabledText)
        }
    }

    // Multi-line literals (no `+`): F065's scan rejects string pieces joined around "Accessibility".
    static let absentText = """
        Live needs the stop gesture (Esc twice), but handcuffs can't watch the keyboard. Allow the app that \
        runs hc in System Settings > Privacy & Security > Input Monitoring and Accessibility, then quit and \
        reopen that app and start a new session.
        """
    static let disabledText = """
        Live needs the stop gesture (Esc twice), but macOS turned the keyboard watch off. Start a new \
        session; if it happens again, check Input Monitoring and Accessibility in System Settings > \
        Privacy & Security.
        """
    static let secureText = """
        Live needs the stop gesture (Esc twice), but another app has secure keyboard entry on (a password \
        field or Terminal's Secure Keyboard Entry), so Esc can't be seen. Turn it off and try again.
        """
}

/// Why the tap isn't ok.
public enum StopTapCause: String, Equatable, Sendable {
    /// `HC_STOP_TAP=off`.
    case off
    /// `CGPreflightListenEventAccess()` was false (Input Monitoring).
    case noListenAccess
    /// `CGEvent.tapCreate` returned NULL, or its thread couldn't attach it.
    case createFailed
    /// Disabled by the system and the bounded re-enable didn't take, or the tap thread died.
    case disabled
    /// Secure Event Input is on in some app: the session tap sees no keys.
    case secureInput
}

public enum StopTapHealth: Equatable, Sendable {
    case ok
    case unhealthy(StopTapCause)
    case absent(StopTapCause)

    /// The v1 heartbeat value.
    public var wire: TapState {
        switch self {
        case .ok: .ok
        case .unhealthy: .unhealthy
        case .absent: .absent
        }
    }
}

public struct StopTapRefusal: Equatable, Sendable {
    public let cause: StopTapCause
    public let message: String
}

/// Forwards to the real (or fake) backend and remembers the last preflight answer, so a refusal can say
/// whether listen access was missing. Adds no calls of its own.
private final class AccessRecorder: TapBackend, @unchecked Sendable {
    private let base: TapBackend
    private let lock = NSLock()
    private var last: Bool?

    init(_ base: TapBackend) {
        self.base = base
    }

    var lastPreflight: Bool? { lock.withLock { last } }

    func preflightListenAccess() -> Bool {
        let granted = base.preflightListenAccess()
        lock.withLock { last = granted }
        return granted
    }

    func createKeyDownTap(options: TapOptions, handler: @escaping @Sendable (TapEvent) -> Void) throws
        -> TapHandle
    {
        try base.createKeyDownTap(options: options, handler: handler)
    }

    func enable(_ handle: TapHandle) { base.enable(handle) }
    func isEnabled(_ handle: TapHandle) -> Bool { base.isEnabled(handle) }
    func invalidate(_ handle: TapHandle) { base.invalidate(handle) }
}

/// Lets StopController's `onTapLost` reach the monitor that owns it without a strong cycle.
private final class LostRelay: @unchecked Sendable {
    private let lock = NSLock()
    private weak var _monitor: StopTapMonitor?

    var monitor: StopTapMonitor? {
        get { lock.withLock { _monitor } }
        set { lock.withLock { _monitor = newValue } }
    }
}
