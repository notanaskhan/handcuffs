import CoreGraphics
import Foundation

// The real key-down tap. Compiled, never run in tests (no TCC, no real input in tests).
// It only listens: the callback returns every event unchanged, so Esc still reaches apps, and this
// file has no posting APIs (a static scan checks both).
//
// Apple docs (checked 2026-12-17, macOS 26 SDK):
// https://developer.apple.com/documentation/coregraphics/cgevent/tapcreate(tap:place:options:eventsofinterest:callback:userinfo:)
// https://developer.apple.com/documentation/coregraphics/cgeventtapoptions/listenonly
// https://developer.apple.com/documentation/coregraphics/cgpreflightlisteneventaccess()
// https://developer.apple.com/documentation/coregraphics/cgevent/tapenable(tap:enable:)
// https://developer.apple.com/documentation/coregraphics/cgevent/tapisenabled(tap:)
// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbytimeout
// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbyuserinput
// https://developer.apple.com/documentation/coregraphics/cgeventfield/keyboardeventautorepeat
// Secure Event Input (no keys reach the tap while on; F035 checks it):
// https://developer.apple.com/library/archive/technotes/tn2150/_index.html (IsSecureEventInputEnabled, HIToolbox CarbonEventsCore.h)

/// State for one tap, shared with its run-loop thread and its C callback.
private final class TapBox: @unchecked Sendable {
    let handler: @Sendable (TapEvent) -> Void
    private let lock = NSLock()
    private var port: CFMachPort?
    private var runLoop: CFRunLoop?
    /// True from the moment the source is on the run loop until `CFRunLoopRun()` returns.
    private var running = false

    init(handler: @escaping @Sendable (TapEvent) -> Void) {
        self.handler = handler
    }

    func set(port: CFMachPort) { lock.withLock { self.port = port } }

    /// Called on the tap thread once its source is on the run loop, before `ready` is signalled.
    func markRunning(_ runLoop: CFRunLoop) {
        lock.withLock {
            self.runLoop = runLoop
            running = true
        }
    }

    /// Called on the tap thread when it could not attach the tap, before `ready` is signalled.
    func markFailed() { lock.withLock { running = false } }

    /// Called on the tap thread after `CFRunLoopRun()` returns, for whatever reason.
    func markExited() {
        lock.withLock {
            running = false
            runLoop = nil
        }
    }

    /// Whether the run-loop thread is alive and serving the tap.
    var isRunning: Bool { lock.withLock { running && runLoop != nil } }

    var machPort: CFMachPort? { lock.withLock { port } }

    /// Runs on the tap thread. Re-enables first on a disabled notice, then reports the decoded event.
    func receive(type: CGEventType, event: CGEvent) {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput, let port = machPort {
            CGEvent.tapEnable(tap: port, enable: true)
        }
        if let decoded = KeyEventDecoder.decode(type: type, event: event) { handler(decoded) }
    }

    /// Disables and invalidates the port, then stops the run loop so the thread exits.
    func tearDown() {
        let (port, runLoop) = lock.withLock {
            defer {
                self.port = nil
                self.runLoop = nil
            }
            return (self.port, self.runLoop)
        }
        if let port {
            CGEvent.tapEnable(tap: port, enable: false)
            CFMachPortInvalidate(port)
        }
        if let runLoop { CFRunLoopStop(runLoop) }
    }
}

/// The tap callback. Listen-only: it observes and always hands the incoming event back unchanged.
private func stopTapCallback(
    proxy: CGEventTapProxy, type: CGEventType, event: CGEvent, userInfo: UnsafeMutableRawPointer?
) -> Unmanaged<CGEvent>? {
    if let userInfo {
        Unmanaged<TapBox>.fromOpaque(userInfo).takeUnretainedValue().receive(type: type, event: event)
    }
    return Unmanaged.passUnretained(event)
}

/// `TapBackend` over a real `.cgSessionEventTap`, `.listenOnly`, key-down only, on its own thread.
public final class RealTapBackend: TapBackend, @unchecked Sendable {
    private let lock = NSLock()
    private var boxes: [TapHandle: TapBox] = [:]
    private var nextID = 1

    public init() {}

    /// vision-p2 (ADR 0076): pointer activity for the computer-use yield (moves, drags, scrolls, other-button
    /// downs). Still the same listen-only session tap; tapCreate's docs gate only key events on access.
    static let activityMask: CGEventMask =
        [
            CGEventType.mouseMoved, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged,
            .otherMouseDown,
            .scrollWheel, .flagsChanged,  // fix-actions: modifier presses are the user's hands (Hands)
        ].reduce(CGEventMask(0)) { $0 | CGEventMask(1) << CGEventMask($1.rawValue) }
        | KeyEventDecoder.gestureTypes.reduce(CGEventMask(0)) { $0 | CGEventMask(1) << CGEventMask($1) }

    public func preflightListenAccess() -> Bool {
        CGPreflightListenEventAccess()
    }

    public func createKeyDownTap(options: TapOptions, handler: @escaping @Sendable (TapEvent) -> Void) throws
        -> TapHandle
    {
        guard options.listenOnly else { throw StopError.tapUnavailable }
        let box = TapBox(handler: handler)
        // F053: mouse-downs too (takeover during a held bring-forward). The same listen-only session tap: Apple's
        // tapCreate docs gate only key up/down events on access, so mouse events need no new grant (ADR 0037).
        let mask =
            CGEventMask(1) << CGEventMask(CGEventType.keyDown.rawValue)
            | CGEventMask(1) << CGEventMask(CGEventType.leftMouseDown.rawValue)
            | CGEventMask(1) << CGEventMask(CGEventType.rightMouseDown.rawValue)
            | Self.activityMask
        guard
            let port = CGEvent.tapCreate(
                tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
                eventsOfInterest: mask, callback: stopTapCallback,
                userInfo: Unmanaged.passUnretained(box).toOpaque())
        else { throw StopError.tapUnavailable }
        box.set(port: port)
        let ready = DispatchSemaphore(value: 0)
        // The thread closure keeps `box` alive until its run loop stops.
        let thread = Thread {
            guard let port = box.machPort,
                let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, port, 0)
            else {
                box.markFailed()
                ready.signal()
                return
            }
            let runLoop: CFRunLoop = CFRunLoopGetCurrent()
            CFRunLoopAddSource(runLoop, source, .commonModes)
            CGEvent.tapEnable(tap: port, enable: true)
            box.markRunning(runLoop)
            ready.signal()
            CFRunLoopRun()
            box.markExited()
        }
        thread.name = "handcuffs.stop.tap"
        thread.qualityOfService = .userInteractive
        thread.start()
        ready.wait()
        // Fail closed: a tap whose thread could not attach it would look enabled but see nothing.
        guard box.isRunning else {
            CFMachPortInvalidate(port)
            throw StopError.tapUnavailable
        }
        return lock.withLock {
            let handle = TapHandle(id: nextID)
            nextID += 1
            boxes[handle] = box
            return handle
        }
    }

    public func enable(_ handle: TapHandle) {
        guard let port = box(handle)?.machPort else { return }
        CGEvent.tapEnable(tap: port, enable: true)
    }

    public func isEnabled(_ handle: TapHandle) -> Bool {
        // A port can report enabled after its run-loop thread has gone; that tap sees nothing.
        guard let box = box(handle), box.isRunning, let port = box.machPort else { return false }
        return CGEvent.tapIsEnabled(tap: port)
    }

    public func invalidate(_ handle: TapHandle) {
        let removed = lock.withLock { boxes.removeValue(forKey: handle) }
        removed?.tearDown()
    }

    private func box(_ handle: TapHandle) -> TapBox? {
        lock.withLock { boxes[handle] }
    }
}
