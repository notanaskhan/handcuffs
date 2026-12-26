import CoreGraphics

/// F120 (spec S-7; contract § 0.7, Rev 1 E2): whether the user is physically holding a key or a mouse button
/// right now, from the HID system state (hardware only: our own `postToPid` events never change it).
/// `CGEventSourceKeyState` / `CGEventSourceButtonState` (CGEventSource.h, macOS SDK 27.3), read-only.
/// Caps Lock (kVK_CapsLock 57) is skipped: it reads as down while locked on. Compiled, never called by tests
/// (they inject a closure through `ActWorld.userInputDown`).
public enum UserInput {
    static let capsLock: CGKeyCode = 57

    /// fix-actions: what is down, modifiers apart (Hands decides whether a lone modifier is stuck).
    public static func state() -> HandsState {
        var state = HandsState(pressed: false)
        for code in 0..<CGKeyCode(128) where code != capsLock {
            guard CGEventSource.keyState(.hidSystemState, key: code) else { continue }
            if Hands.modifierCodes.contains(UInt16(code)) {
                state.modifiers.append(UInt16(code))
            } else {
                state.pressed = true
            }
        }
        for button in [CGMouseButton.left, .right, .center]
        where CGEventSource.buttonState(.hidSystemState, button: button) {
            state.pressed = true
        }
        return state
    }

    /// fix-actions: milliseconds since the last hardware input event of any kind (the act path's stand-in for
    /// the stop tap's record). `CGEventSource.secondsSinceLastEventType(_:eventType:)` with kCGAnyInputEventType.
    public static func msSinceInput() -> Int64? {
        guard let any = CGEventType(rawValue: ~0) else { return nil }
        let seconds = CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: any)
        return seconds.isFinite && seconds >= 0 ? Int64(seconds * 1000) : nil
    }

    public static func isDown() -> Bool {
        for code in 0..<CGKeyCode(128) where code != capsLock {
            if CGEventSource.keyState(.hidSystemState, key: code) { return true }
        }
        for button in [CGMouseButton.left, .right, .center] {
            if CGEventSource.buttonState(.hidSystemState, button: button) { return true }
        }
        return false
    }
}
