/// fix-actions (launch test 2026-12-26): whether the user's hands are on the keyboard or mouse right now, for
/// the "never post while the user holds a key or a button" rule (F120, CuChecks row 10, ActChecks).
///
/// The HID state alone blamed the user forever: a left Shift whose key-up never came read as held, so every
/// step waited 1 s and was refused `user_active` ("Paused — you're using the Mac"). Now a non-modifier key or
/// a mouse button down still always counts; a modifier down counts only while the user's own input (the stop
/// tap's key, click, move and scroll events, never ours) came within `stuckAfterMs`. A modifier held with no
/// input for longer is stuck: ignored for the hands check (and released when it is one of our own chord
/// modifiers, `HeldLedger.releaseChordModifier`). Real typing is unchanged: every key down is fresh input
/// (`ScreenOwner.userActive` refuses at once), and so is a click or a move.
public struct HandsState: Sendable, Equatable {
    /// A non-modifier key or a mouse button is down.
    public var pressed: Bool
    /// The modifier keycodes down (54–63, Caps Lock left out: it reads as down while locked on).
    public var modifiers: [UInt16]

    public init(pressed: Bool, modifiers: [UInt16] = []) {
        self.pressed = pressed
        self.modifiers = modifiers
    }
}

public enum Hands {
    public static let stuckAfterMs: Int64 = 2000
    /// kVK_RightCommand 54, Command 55, Shift 56, Option 58, Control 59, RightShift 60, RightOption 61,
    /// RightControl 62, Function 63 (HIToolbox Events.h). Caps Lock 57 is never read.
    public static let modifierCodes: Set<UInt16> = [54, 55, 56, 58, 59, 60, 61, 62, 63]

    /// The modifiers down with no user input for at least `stuckAfterMs` (`sinceInputMs` nil: none seen).
    public static func stuck(_ state: HandsState, sinceInputMs: Int64?) -> [UInt16] {
        if let ms = sinceInputMs, ms < stuckAfterMs { return [] }
        return state.modifiers
    }

    /// True while the user holds a key or a button (stuck modifiers left out).
    public static func busy(_ state: HandsState, sinceInputMs: Int64?) -> Bool {
        state.pressed || (!state.modifiers.isEmpty && stuck(state, sinceInputMs: sinceInputMs).isEmpty)
    }
}
