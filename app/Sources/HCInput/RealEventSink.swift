import CoreGraphics
import Foundation

/// The real `EventSink`: builds one CGEvent and posts it to one process with `postToPid`, never to a
/// system-wide or session tap, so a stop can't inject a key-up into whatever app is frontmost.
/// Compiled, never constructed or run in tests (static check).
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
        if case .key = event.input, !event.text.isEmpty {
            guard event.text.count <= HeldLedger.maxUnicodeUnits else { throw EventSinkError.couldNotCreate }
            event.text.withUnsafeBufferPointer { units in
                cgEvent.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units.baseAddress)
            }
        }
        cgEvent.postToPid(pid_t(event.pid))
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
