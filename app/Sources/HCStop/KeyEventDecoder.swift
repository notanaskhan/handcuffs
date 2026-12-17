import CoreGraphics
import Foundation

/// Turns what a tap callback receives into a `TapEvent`. Pure: reads fields, never changes or posts.
///
/// - Key-downs become `(keycode, autorepeat)`. Modifier flags are ignored, so Esc with modifiers still
///   counts toward a stop, as does a synthetic Esc (both on the safe side).
/// - `tapDisabledByTimeout` / `tapDisabledByUserInput` become `.disabled`, never a key, so they go to
///   re-enable and never to the detector.
/// - Every other type is ignored.
///
/// https://developer.apple.com/documentation/coregraphics/cgeventfield/keyboardeventkeycode
/// https://developer.apple.com/documentation/coregraphics/cgeventfield/keyboardeventautorepeat
/// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbytimeout
/// https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbyuserinput
public enum KeyEventDecoder {
    public static func decode(type: CGEventType, event: CGEvent) -> TapEvent? {
        switch type {
        case .tapDisabledByTimeout:
            return .disabled(.timeout)
        case .tapDisabledByUserInput:
            return .disabled(.userInput)
        case .keyDown:
            let keycode = event.getIntegerValueField(.keyboardEventKeycode)
            let autorepeat = event.getIntegerValueField(.keyboardEventAutorepeat) != 0
            return .keyDown(KeyDown(keycode: keycode, autorepeat: autorepeat))
        default:
            return nil
        }
    }
}
