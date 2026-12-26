import AppKit
import CoreGraphics
import Foundation

/// The real `EventSink`: builds one CGEvent per call. Keys and modifiers go to one process with `postToPid`,
/// never to a system-wide or session tap, so a stop can't inject a key-up into whatever app is frontmost.
/// pointer-click (ADR 0071): a mouse button goes to the HID event tap at its recorded point
/// (`post(tap: .cghidEventTap)`), because the window server must route a click to the window under the point
/// (a pid-addressed click carries no window). Only `PointerClick` downs a button, after it checked that the
/// window under the point is the target app's and the AX hit-test there is the target; an up at the recorded
/// point is a harmless spare. Compiled, never constructed or run in tests (static check).
///
/// Apple docs (checked 2026-12-17):
/// https://developer.apple.com/documentation/coregraphics/cgevent/posttopid(_:)
/// https://developer.apple.com/documentation/coregraphics/cgevent/init(keyboardeventsource:virtualkey:keydown:)
/// https://developer.apple.com/documentation/coregraphics/cgevent/init(mouseeventsource:mousetype:mousecursorposition:mousebutton:)
/// https://developer.apple.com/documentation/coregraphics/cgmousebutton
/// https://developer.apple.com/documentation/coregraphics/cgeventflags
/// keystroke-typing (checked 2026-12-22): a key event's `text` goes on it with
/// https://developer.apple.com/documentation/coregraphics/cgevent/keyboardsetunicodestring(stringlength:unicodestring:)
/// (macOS 10.4+). Its Discussion: "application frameworks may ignore the Unicode string in a keyboard event and
/// do their own translation based on the virtual keycode", hence the typing executor's mandatory read-back.
/// pointer-click (checked 2026-12-23):
/// https://developer.apple.com/documentation/coregraphics/cgevent/post(tap:) (macOS 10.4+: "posted immediately
/// before any event taps instantiated for that location")
/// https://developer.apple.com/documentation/coregraphics/cgeventtaplocation/cghideventtap
/// https://developer.apple.com/documentation/coregraphics/cgwarpmousecursorposition(_:) (macOS 10.0+: moves the
/// pointer "without generating or posting any events")
/// https://developer.apple.com/documentation/coregraphics/cgevent/location
/// https://developer.apple.com/documentation/coregraphics/cgeventsource/secondssincelasteventtype(_:eventtype:)
public struct RealEventSink: EventSink {
    public init() {}

    public func post(_ event: InputEvent) throws {
        let built: CGEvent?
        switch event.input {
        case .key(let code):
            built = CGEvent(keyboardEventSource: nil, virtualKey: CGKeyCode(code), keyDown: event.down)
        case .modifier(let modifier):
            built = CGEvent(
                keyboardEventSource: nil, virtualKey: CGKeyCode(modifier.keycode), keyDown: event.down)
        case .button(let button):
            built = Self.mouse(button, down: event.down, at: event.location)
        }
        guard let cgEvent = built else { throw EventSinkError.couldNotCreate }
        cgEvent.flags = Self.flags(event.flags)
        Self.mark(cgEvent)
        if case .key = event.input, !event.text.isEmpty {
            guard event.text.count <= HeldLedger.maxUnicodeUnits else { throw EventSinkError.couldNotCreate }
            event.text.withUnsafeBufferPointer { units in
                cgEvent.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units.baseAddress)
            }
        }
        if case .button = event.input {
            if event.clickState > 0 {  // vision-core: double / triple clicks
                cgEvent.setIntegerValueField(.mouseEventClickState, value: Int64(event.clickState))
            }
            cgEvent.post(tap: .cghidEventTap)
            return
        }
        cgEvent.postToPid(pid_t(event.pid))
    }

    /// vision-core: a move, a left drag step or a scroll at the point, to the HID tap (the window server routes
    /// it to the window under the point, as for a click). Docs (checked 2026-12-23):
    /// https://developer.apple.com/documentation/coregraphics/cgevent/init(scrollwheelevent2source:units:wheelcount:wheel1:wheel2:wheel3:)
    public func postMotion(_ motion: MotionEvent) throws {
        let point = CGPoint(x: motion.location.x, y: motion.location.y)
        let built: CGEvent?
        switch motion.kind {
        case .move:
            built = CGEvent(
                mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)
        case .drag:
            built = CGEvent(
                mouseEventSource: nil, mouseType: .leftMouseDragged, mouseCursorPosition: point,
                mouseButton: .left)
        case .scroll(let dx, let dy):
            built = CGEvent(
                scrollWheelEvent2Source: nil, units: .line, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0)
            built?.location = point
        }
        guard let cgEvent = built else { throw EventSinkError.couldNotCreate }
        Self.mark(cgEvent)
        cgEvent.flags = Self.flags(motion.flags)
        cgEvent.post(tap: .cghidEventTap)
    }

    /// vision-p2 (ADR 0076): one whole system chord (only the three `SystemChord` cases: ⌘Space, ⌃←, ⌃→) at the
    /// HID tap, where the window server reads system hotkeys: modifier down, key down, key up, modifier up, all
    /// built before the first is posted (nothing is posted if one can't be built). Docs (checked 2026-12-23):
    /// https://developer.apple.com/documentation/coregraphics/cgevent/post(tap:)
    public func postChord(_ chord: SystemChord) throws {
        let flags = Self.flags([chord.modifier])
        let steps: [(UInt16, Bool, CGEventFlags)] = [
            (chord.modifier.keycode, true, flags), (chord.keycode, true, flags),
            (chord.keycode, false, flags),
            (chord.modifier.keycode, false, []),
        ]
        let events = steps.compactMap { code, down, flags -> CGEvent? in
            let event = CGEvent(keyboardEventSource: nil, virtualKey: CGKeyCode(code), keyDown: down)
            event?.flags = flags
            return event
        }
        guard events.count == steps.count else { throw EventSinkError.couldNotCreate }
        for event in events {
            Self.mark(event)
            event.post(tap: .cghidEventTap)
        }
    }

    /// fix-actions: one marked key-up for a chord modifier whose up was lost (HeldLedger+Chords), at the HID tap
    /// where the chord was posted.
    public func postModifierUp(_ modifier: Modifier) throws {
        guard
            let event = CGEvent(
                keyboardEventSource: nil, virtualKey: CGKeyCode(modifier.keycode), keyDown: false)
        else { throw EventSinkError.couldNotCreate }
        event.flags = []
        Self.mark(event)
        event.post(tap: .cghidEventTap)
    }

    /// sys-controls (ADR 0078): one system media or volume key (only the six `MediaKey` cases) at the HID tap, where
    /// the system's media and volume handling reads it: an aux-control system-defined key down, then key up, both
    /// built before the first is posted. Docs (checked 2026-12-24):
    /// https://developer.apple.com/documentation/appkit/nsevent/otherevent(with:location:modifierflags:timestamp:windownumber:context:subtype:data1:data2:)
    /// https://developer.apple.com/documentation/appkit/nsevent/eventtype/systemdefined
    /// https://developer.apple.com/documentation/appkit/nsevent/cgevent (macOS 10.5+)
    public func postMedia(_ key: MediaKey) throws {
        let media = [true, false].compactMap { down -> CGEvent? in
            NSEvent.otherEvent(
                with: .systemDefined, location: CGPoint(x: 0, y: 0),
                modifierFlags: NSEvent.ModifierFlags(rawValue: UInt(MediaKey.state(down: down) << 8)),
                timestamp: 0, windowNumber: 0, context: nil, subtype: MediaKey.auxControlSubtype,
                data1: key.data1(down: down), data2: MediaKey.data2)?.cgEvent
        }
        guard media.count == 2 else { throw EventSinkError.couldNotCreate }
        for event in media {
            Self.mark(event)
            event.post(tap: .cghidEventTap)
        }
    }

    /// vision-p2 (ADR 0076): every event we post carries `InputMarker.value` in `eventSourceUserData`, so the
    /// stop tap never reads our own input as the user's. Docs (checked 2026-12-23):
    /// https://developer.apple.com/documentation/coregraphics/cgeventfield/eventsourceuserdata
    private static func mark(_ event: CGEvent) {
        event.setIntegerValueField(.eventSourceUserData, value: InputMarker.value)
    }

    /// Nil (so `post` throws `couldNotCreate`) when there is no recorded point: a button event is
    /// never guessed at the pointer or at (0, 0).
    private static func mouse(_ button: MouseButton, down: Bool, at location: InputPoint?) -> CGEvent? {
        guard let location else { return nil }
        let type: CGEventType
        let cgButton: CGMouseButton
        switch button {
        case .left:
            (type, cgButton) = (down ? .leftMouseDown : .leftMouseUp, .left)
        case .right:
            (type, cgButton) = (down ? .rightMouseDown : .rightMouseUp, .right)
        case .other(let number):
            guard let raw = CGMouseButton(rawValue: UInt32(number)) else { return nil }
            (type, cgButton) = (down ? .otherMouseDown : .otherMouseUp, raw)
        }
        let point = CGPoint(x: location.x, y: location.y)
        return CGEvent(
            mouseEventSource: nil, mouseType: type, mouseCursorPosition: point, mouseButton: cgButton)
    }

    private static func flags(_ modifiers: Set<Modifier>) -> CGEventFlags {
        var flags: CGEventFlags = []
        for modifier in modifiers {
            switch modifier {
            case .command: flags.insert(.maskCommand)
            case .shift: flags.insert(.maskShift)
            case .option: flags.insert(.maskAlternate)
            case .control: flags.insert(.maskControl)
            case .function: flags.insert(.maskSecondaryFn)
            }
        }
        return flags
    }
}

/// pointer-click (ADR 0071): the user's pointer, read and put back. Reads the position and how long ago the
/// user moved the mouse (HID system state); `warp` moves the pointer without posting any event. It never clicks
/// (only `RealEventSink`'s button path does, through the ledger). Built only in `HCClient/ActWiring.swift`.
public struct RealPointer: Sendable {
    public init() {}

    /// The pointer position (global top-left points), or nil.
    public func location() -> InputPoint? {
        guard let point = CGEvent(source: nil)?.location, point.x.isFinite, point.y.isFinite else {
            return nil
        }
        return InputPoint(x: Double(point.x), y: Double(point.y))
    }

    public func warp(to point: InputPoint) -> Bool {
        guard point.x.isFinite, point.y.isFinite else { return false }
        return CGWarpMouseCursorPosition(CGPoint(x: point.x, y: point.y)) == .success
    }

    /// Milliseconds since the last user mouse move, drag or scroll (0 when it can't be read: fail closed).
    public func msSinceUserMouse() -> Int {
        let kinds: [CGEventType] = [.mouseMoved, .leftMouseDragged, .rightMouseDragged, .scrollWheel]
        let seconds = kinds.map { CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: $0) }
            .min()
        guard let seconds, seconds.isFinite, seconds >= 0 else { return 0 }
        return Int(min(seconds, 86_400) * 1000)
    }
}
