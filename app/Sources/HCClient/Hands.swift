/// fix-actions (launch test 2026-12-26; security review): whether the user's hands are on the keyboard or mouse,
/// for the "never post while the user holds a key or a button" rule (F120, CuChecks row 10).
///
/// A key or a mouse button down always counts. A modifier down counts too, however long it is held, unless it
/// is stuck by our own doing: its last down (the stop tap's flagsChanged) was our own marked event, it is a
/// modifier the ledger chorded, it has been down for `stuckAfterMs`, and no user down came since. Only such a
/// modifier is ignored (and released by the ledger, HeldLedger+Chords). A modifier never seen go down (pressed
/// before the tap ran) is the user's: the check fails toward busy.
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

    /// The modifiers down that are stuck by our own doing (`ours`: see the type docs).
    public static func stuck(_ state: HandsState, ours: (UInt16) -> Bool) -> [UInt16] {
        state.modifiers.filter(ours)
    }

    /// True while the user holds a key, a button or any modifier that isn't stuck by our own doing.
    public static func busy(_ state: HandsState, ours: (UInt16) -> Bool) -> Bool {
        state.pressed || state.modifiers.contains { !ours($0) }
    }
}
