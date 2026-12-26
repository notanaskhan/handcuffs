import CoreGraphics
import Foundation

/// Turns what a tap callback receives into a `TapEvent`. Pure: reads fields, never changes or posts.
///
/// - Key-downs become `(keycode, autorepeat)`. Modifier flags are ignored, so Esc with modifiers still
///   counts toward a stop, as does a synthetic Esc (both on the safe side).
/// - `tapDisabledByTimeout` / `tapDisabledByUserInput` become `.disabled`, never a key, so they go to
///   re-enable and never to the detector.
/// - F053: every key-down also carries its source pid; left and right mouse-downs become `.mouseDown` (the
///   takeover signal during a held bring-forward, never a stop).
/// - Every other type is ignored.
///
/// https://developer.apple.com/documentation/coregraphics/cgeventfield/keyboardeventkeycode
/// https://developer.apple.com/documentation/coregraphics/cgeventfield/keyboardeventautorepeat
/// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbytimeout
/// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbyuserinput
/// - vision-p2 (ADR 0076): mouse moves, drags, scrolls and other-button downs become `.pointer` (user activity
///   only). An event carrying our `EventMarker` in `eventSourceUserData` reports `ownPID` as its source, so
///   everything downstream treats it as ours (a marked Esc still counts toward a stop: the detector ignores
///   the source).
///   https://developer.apple.com/documentation/coregraphics/cgeventfield/eventsourceuserdata
public enum KeyEventDecoder {
    public static func decode(type: CGEventType, event: CGEvent, ownPID: Int64 = Int64(getpid())) -> TapEvent?
    {
        let marked = event.getIntegerValueField(.eventSourceUserData) == EventMarker.value
        func source() -> Int64 { marked ? ownPID : event.getIntegerValueField(.eventSourceUnixProcessID) }
        switch type {
        case .tapDisabledByTimeout:
            return .disabled(.timeout)
        case .tapDisabledByUserInput:
            return .disabled(.userInput)
        case .keyDown:
            let keycode = event.getIntegerValueField(.keyboardEventKeycode)
            let autorepeat = event.getIntegerValueField(.keyboardEventAutorepeat) != 0
            return .keyDown(KeyDown(keycode: keycode, autorepeat: autorepeat, sourcePID: source()))
        case .leftMouseDown, .rightMouseDown:
            return .mouseDown(sourcePID: source())
        case .mouseMoved, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged, .otherMouseDown,
            .scrollWheel:
            return .pointer(sourcePID: source())
        case .flagsChanged:
            let code = UInt16(clamping: event.getIntegerValueField(.keyboardEventKeycode))
            guard let bit = deviceBits[code] else { return nil }
            let down = event.flags.rawValue & bit != 0
            return .modifier(ModifierChange(keycode: code, down: down, sourcePID: source()))
        default:
            // fix-actions: trackpad gestures (NSEvent types: rotate 18, begin/end gesture 19/20, gesture 29,
            // magnify 30, swipe 31, smart magnify 32, pressure 34) are the user's hands too
            return gestureTypes.contains(type.rawValue) ? .pointer(sourcePID: source()) : nil
        }
    }

    public static let gestureTypes: Set<UInt32> = [18, 19, 20, 29, 30, 31, 32, 34]

    /// The device-dependent flag bit of each modifier key (IOKit IOLLEvent.h NX_DEVICE*KEYMASK), so a left key
    /// going up while the right one is held reads as up. Caps Lock (57) is never a modifier here.
    static let deviceBits: [UInt16: UInt64] = [
        59: 0x0001, 56: 0x0002, 60: 0x0004, 55: 0x0008, 54: 0x0010, 58: 0x0020, 61: 0x0040, 62: 0x2000,
        63: 0x80_0000,
    ]
}
