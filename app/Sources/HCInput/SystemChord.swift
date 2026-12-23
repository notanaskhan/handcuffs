import Foundation

/// vision-p2 (ADR 0076): the value every event the real sink posts carries in `eventSourceUserData`, so the
/// client's listen-only tap can tell our input from the user's (HCStop's `EventMarker.value`, held equal by a
/// client test: HCInput imports nothing but Foundation).
public enum InputMarker {
    public static let value: Int64 = 0x6863_6375_6666_7331  // "hccuffs1"
}

/// vision-p2 (ADR 0076): the only key chords ever posted at the HID tap, as one complete chord (modifier down,
/// key down, key up, modifier up) in a single sink call, so nothing stays held. A pid-addressed key never
/// reaches the system's own hotkeys (Spotlight, Spaces), so these three go where the window server reads
/// hotkeys. Nothing else may be: the allowlist is this closed enum, and `matching` is the one way in.
public enum SystemChord: CaseIterable, Equatable, Sendable {
    /// ⌘Space
    case spotlight
    /// ⌃← (the Space on the left)
    case spaceLeft
    /// ⌃→ (the Space on the right)
    case spaceRight

    public var modifier: Modifier {
        switch self {
        case .spotlight: .command
        case .spaceLeft, .spaceRight: .control
        }
    }

    /// kVK_Space 49, kVK_LeftArrow 123, kVK_RightArrow 124 (layout-independent keys).
    public var keycode: UInt16 {
        switch self {
        case .spotlight: 49
        case .spaceLeft: 123
        case .spaceRight: 124
        }
    }

    /// The chord for exactly this modifier set and keycode, or nil (anything else is never a system chord).
    public static func matching(modifiers: Set<Modifier>, keycode: UInt16) -> SystemChord? {
        allCases.first { $0.keycode == keycode && modifiers == [$0.modifier] }
    }
}
