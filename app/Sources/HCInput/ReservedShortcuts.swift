import Foundation

/// F064 (contract § 2 H2, ADR 0039): shortcuts handcuffs itself registers system-wide, refused for every
/// agent `keys` act (`wrong_app`) so the agent can never open the task bar. Carbon's `RegisterEventHotKey`
/// matches a **virtual keycode** plus modifiers, whatever the layout, so the match is on the keycode the
/// combo would post (after `KeyLayout`), not on its key name. Superset match, as `SystemCombos`: a combo
/// whose modifiers contain an entry's is refused too.
///
/// The table is every F180 task-bar preset (`HCAppCore.Hotkey.presets`), whichever is active: the app stores
/// presets only, so the client needs no cross-process read. A drift test in HCClientTests keeps the two equal.
/// F102 (ADR 0043): plus every push-to-talk preset (`HCAppCore.PushToTalk.presets`), in the same drift test.
public enum ReservedShortcuts {
    public struct Entry: Hashable, Sendable {
        public var keycode: UInt16
        public var modifiers: Set<Modifier>

        public init(keycode: UInt16, modifiers: Set<Modifier>) {
            self.keycode = keycode
            self.modifiers = modifiers
        }
    }

    /// kVK_Space 49, kVK_ANSI_T 17, kVK_ANSI_V 9, kVK_ANSI_M 46.
    public static let entries: [Entry] = [
        Entry(keycode: 49, modifiers: [.control, .option]),  // ⌃⌥Space (the default)
        Entry(keycode: 49, modifiers: [.control, .option, .command]),  // ⌃⌥⌘Space
        Entry(keycode: 17, modifiers: [.control, .option, .command]),  // ⌃⌥⌘T
        Entry(keycode: 9, modifiers: [.control, .option]),  // ⌃⌥V (push-to-talk, the default)
        Entry(keycode: 9, modifiers: [.control, .option, .command]),  // ⌃⌥⌘V
        Entry(keycode: 46, modifiers: [.control, .option, .command]),  // ⌃⌥⌘M
    ]

    public static func isReserved(_ combo: KeyCombo, keycode: UInt16) -> Bool {
        entries.contains { $0.keycode == keycode && $0.modifiers.isSubset(of: combo.modifiers) }
    }
}
