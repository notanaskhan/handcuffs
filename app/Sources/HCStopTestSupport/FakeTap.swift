import Foundation
import HCStop

/// Scripted `TapBackend` for tests: no event tap, no TCC, no run loop. Records every call.
/// `deliver` calls the handler synchronously on the caller's thread, standing in for the tap thread.
public final class FakeTap: TapBackend, @unchecked Sendable {
    public enum Call: Equatable, Sendable {
        case preflight
        case create(TapOptions)
        case enable(TapHandle)
        case isEnabled(TapHandle)
        case invalidate(TapHandle)
    }

    private let lock = NSLock()
    private var _calls: [Call] = []
    private var handlers: [TapHandle: @Sendable (TapEvent) -> Void] = [:]
    private var enabled: [TapHandle: Bool] = [:]
    private var threadDead: Set<TapHandle> = []
    private var nextID = 1

    /// What `preflightListenAccess()` reports.
    public var access = true
    /// When true, `createKeyDownTap` throws `StopError.tapUnavailable`.
    public var createFails = false
    /// When false, `enable` leaves the tap disabled (a re-enable that does not take).
    public var enableTakes = true
    /// When true, the run-loop thread fails to start: like the real backend, the port is
    /// invalidated and `createKeyDownTap` throws `StopError.tapUnavailable`.
    public var threadFailsOnCreate = false

    public init() {}

    public var calls: [Call] { lock.withLock { _calls } }

    /// Handles whose run-loop thread is still alive (created and not invalidated).
    public var liveHandles: [TapHandle] { lock.withLock { handlers.keys.sorted { $0.id < $1.id } } }

    public func preflightListenAccess() -> Bool {
        lock.withLock { _calls.append(.preflight) }
        return access
    }

    public func createKeyDownTap(options: TapOptions, handler: @escaping @Sendable (TapEvent) -> Void) throws
        -> TapHandle
    {
        try lock.withLock {
            _calls.append(.create(options))
            if createFails { throw StopError.tapUnavailable }
            let handle = TapHandle(id: nextID)
            nextID += 1
            if threadFailsOnCreate {
                _calls.append(.invalidate(handle))
                throw StopError.tapUnavailable
            }
            handlers[handle] = handler
            enabled[handle] = true
            return handle
        }
    }

    public func enable(_ handle: TapHandle) {
        lock.withLock {
            _calls.append(.enable(handle))
            if enableTakes, handlers[handle] != nil, !threadDead.contains(handle) { enabled[handle] = true }
        }
    }

    public func isEnabled(_ handle: TapHandle) -> Bool {
        lock.withLock {
            _calls.append(.isEnabled(handle))
            return !threadDead.contains(handle) && (enabled[handle] ?? false)
        }
    }

    public func invalidate(_ handle: TapHandle) {
        lock.withLock {
            _calls.append(.invalidate(handle))
            handlers[handle] = nil
            enabled[handle] = false
        }
    }

    /// The run-loop thread exited on its own: the port still says enabled, but nothing is delivered
    /// and `isEnabled` must report false. A re-enable cannot revive it.
    public func endRunLoopThread() {
        lock.withLock {
            for key in handlers.keys { threadDead.insert(key) }
            handlers = [:]
        }
    }

    /// The system disabling the tap without telling us (no disabled event).
    public func silentlyDisable() {
        lock.withLock { for key in enabled.keys { enabled[key] = false } }
    }

    /// Delivers an event to every live tap's handler. An invalidated tap delivers nothing.
    public func deliver(_ event: TapEvent) {
        let live = lock.withLock { Array(handlers.values) }
        for handler in live { handler(event) }
    }

    /// Delivers a key-down; Esc (53) by default.
    public func key(_ keycode: Int64 = 53, autorepeat: Bool = false) {
        deliver(.keyDown(KeyDown(keycode: keycode, autorepeat: autorepeat)))
    }

    /// The system disabled the tap: mark it disabled and deliver the notice, as the OS does.
    public func disable(_ reason: TapDisableReason) {
        silentlyDisable()
        deliver(.disabled(reason))
    }
}

/// A monotonic clock the test moves by hand.
public final class ManualClock: @unchecked Sendable {
    private let lock = NSLock()
    private var value: TimeInterval

    public init(_ start: TimeInterval = 100) {
        value = start
    }

    public var now: TimeInterval { lock.withLock { value } }

    public func set(_ time: TimeInterval) { lock.withLock { value = time } }

    public func advance(_ seconds: TimeInterval) { lock.withLock { value += seconds } }

    /// The closure HCStop takes as its clock.
    public var source: @Sendable () -> TimeInterval { { [self] in now } }
}

/// A `HealthTimer` the test fires by hand.
public final class ManualTimer: HealthTimer, @unchecked Sendable {
    private let lock = NSLock()
    private var tick: (@Sendable () -> Void)?
    public private(set) var interval: TimeInterval?
    public private(set) var cancelled = false
    public private(set) var startCount = 0

    public init() {}

    public func start(every interval: TimeInterval, _ tick: @escaping @Sendable () -> Void) {
        lock.withLock {
            self.interval = interval
            startCount += 1
            self.tick = tick
            cancelled = false
        }
    }

    public func cancel() {
        lock.withLock {
            tick = nil
            cancelled = true
        }
    }

    public var isRunning: Bool { lock.withLock { tick != nil } }

    /// Runs one tick synchronously, if the timer is running.
    public func fire() {
        let current = lock.withLock { tick }
        current?()
    }
}
