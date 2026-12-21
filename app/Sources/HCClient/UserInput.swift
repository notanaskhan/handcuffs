import CoreGraphics

/// F120 (spec S-7; contract § 0.7, Rev 1 E2): whether the user is physically holding a key or a mouse button
/// right now, from the HID system state (hardware only: our own `postToPid` events never change it).
/// `CGEventSourceKeyState` / `CGEventSourceButtonState` (CGEventSource.h, macOS SDK 27.3), read-only.
/// Caps Lock (kVK_CapsLock 57) is skipped: it reads as down while locked on. Compiled, never called by tests
/// (they inject a closure through `ActWorld.userInputDown`).
public enum UserInput {
    static let capsLock: CGKeyCode = 57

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
