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
        default:
            return nil
        }
    }
}
