import Foundation

// HCStop (F031): the client-side stop gesture. A listen-only key-down event tap feeds a
// double-Esc detector, which sets a stop latch that every act path checks.
//
// Known limit (contract Rev 2 item 8): while any app has Secure Event Input on (a password
// field, a terminal's "Secure Keyboard Entry"), the session tap receives no key events, so
// double-Esc silently does nothing. The backstops are the menu-bar Stop and Ctrl-C; F035
// checks `IsSecureEventInputEnabled()` (Carbon/HIToolbox) as part of tap health. HCStop
// itself imports CoreGraphics only, so it does not call that API.
// https://developer.apple.com/library/archive/technotes/tn2150/_index.html
// https://developer.apple.com/documentation/coregraphics/cgevent/tapcreate(tap:place:options:eventsofinterest:callback:userinfo:)

/// How a key-down tap is created. HCStop only ever asks for a listen-only tap: it observes keys,
/// it never filters, modifies or swallows them, so Esc still reaches the frontmost app.
/// https://developer.apple.com/documentation/coregraphics/cgeventtapoptions/listenonly
public struct TapOptions: Equatable, Sendable {
    public var listenOnly: Bool

    public init(listenOnly: Bool) {
        self.listenOnly = listenOnly
    }

    /// The only options HCStop uses.
    public static let listenOnlyKeyDown = TapOptions(listenOnly: true)
}

/// An opaque tap created by a `TapBackend`.
public struct TapHandle: Hashable, Sendable {
    public let id: Int

    public init(id: Int) {
        self.id = id
    }
}

/// One decoded key-down: the virtual keycode and whether it is an auto-repeat.
/// https://developer.apple.com/documentation/coregraphics/cgeventfield/keyboardeventautorepeat
public struct KeyDown: Equatable, Sendable {
    public var keycode: Int64
    public var autorepeat: Bool
    /// F053: the Unix pid of the event's source (`eventSourceUnixProcessID`): our own posted keys carry ours.
    /// https://developer.apple.com/documentation/coregraphics/cgeventfield/eventsourceunixprocessid
    public var sourcePID: Int64

    public init(keycode: Int64, autorepeat: Bool, sourcePID: Int64 = 0) {
        self.keycode = keycode
        self.autorepeat = autorepeat
        self.sourcePID = sourcePID
    }
}

/// Why the system disabled a tap.
/// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbytimeout
/// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbyuserinput
public enum TapDisableReason: Equatable, Sendable {
    case timeout, userInput
}

/// What a tap delivers to its handler. Disabled notices go to re-enable, never to the detector.
public enum TapEvent: Equatable, Sendable {
    case keyDown(KeyDown)
    /// F053: a left or right mouse down (never counts toward a stop), with its source pid.
    case mouseDown(sourcePID: Int64)
    /// vision-p2 (ADR 0076): a mouse move, drag, scroll or other-button down: user activity only (never a stop
    /// and never the F053 takeover), with its source pid.
    case pointer(sourcePID: Int64)
    /// fix-actions: a modifier key went down or up (flagsChanged), with its source pid (ours when marked).
    case modifier(ModifierChange)
    case disabled(TapDisableReason)
}

/// fix-actions: one modifier key's change: its virtual keycode (54–63, never Caps Lock), down or up, the source.
public struct ModifierChange: Equatable, Sendable {
    public var keycode: UInt16
    public var down: Bool
    public var sourcePID: Int64

    public init(keycode: UInt16, down: Bool, sourcePID: Int64) {
        self.keycode = keycode
        self.down = down
        self.sourcePID = sourcePID
    }
}

/// vision-p2 (ADR 0076): what kind of user input the tap saw (the `user_activity` kind).
public enum UserInputKind: String, Equatable, Sendable {
    case key, mouse
}

/// vision-p2 (ADR 0076): the value every event the client posts carries in `eventSourceUserData`
/// (HCInput's `InputMarker.value`, held equal by a client test). An event with it is ours, whatever its pid.
/// https://developer.apple.com/documentation/coregraphics/cgeventfield/eventsourceuserdata
public enum EventMarker {
    public static let value: Int64 = 0x6863_6375_6666_7331  // "hccuffs1"
}

public enum StopError: Error, Equatable, Sendable {
    /// No listen access, or the tap could not be created. F035/F036 refuse Live on this.
    case tapUnavailable
}

/// The only OS seam. Tests use a fake; the real backend is compiled and never run in tests.
public protocol TapBackend: AnyObject, Sendable {
    /// https://developer.apple.com/documentation/coregraphics/cgpreflightlisteneventaccess()
    func preflightListenAccess() -> Bool
    /// Creates a key-down tap. The handler runs on the tap's thread and must not block.
    func createKeyDownTap(options: TapOptions, handler: @escaping @Sendable (TapEvent) -> Void) throws
        -> TapHandle
    /// https://developer.apple.com/documentation/coregraphics/cgevent/tapenable(tap:enable:)
    func enable(_ handle: TapHandle)
    /// https://developer.apple.com/documentation/coregraphics/cgevent/tapisenabled(tap:)
    func isEnabled(_ handle: TapHandle) -> Bool
    /// Disables and invalidates the tap and ends its run-loop thread.
    func invalidate(_ handle: TapHandle)
}

/// Fires the periodic health check (default every 1 s). Injected so tests drive it by hand.
public protocol HealthTimer: AnyObject, Sendable {
    func start(every interval: TimeInterval, _ tick: @escaping @Sendable () -> Void)
    func cancel()
}
