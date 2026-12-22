/// F102 (contract § 0.2, Rev 2 R12; ADR 0043): which shortcut a Carbon hot key event is for. Carbon delivers
/// `kEventHotKeyPressed` (5) and `kEventHotKeyReleased` (6) with the `EventHotKeyID` it was registered with
/// (CarbonEvents.h:4693/:4715, MacOSX 27.3 SDK). Ours carry the signature 'hctb' and the role's id; anything
/// else is not ours (the handler returns `eventNotHandledErr`). Releases are ignored for both roles: the voice key
/// is tap to start (ADR 0068), and macOS reported ⌃/⌥ key-ups 300–400 ms into a press.
public enum HotkeyDispatch {
    public static let signature: UInt32 = 0x6863_7462  // 'hctb'

    public enum Kind: Sendable, Equatable {
        case pressed
        case released
    }

    public enum Route: Sendable, Equatable {
        case press(HotkeyRole)
        case release(HotkeyRole)
    }

    public static func kind(eventKind: UInt32) -> Kind? {
        switch eventKind {
        case 5: .pressed
        case 6: .released
        default: nil
        }
    }

    public static func route(signature: UInt32, id: UInt32, kind: Kind) -> Route? {
        guard signature == Self.signature else { return nil }
        let role: HotkeyRole
        switch id {
        case HotkeyRole.taskBar.carbonID: role = .taskBar
        case HotkeyRole.pushToTalk.carbonID: role = .pushToTalk
        default: return nil
        }
        switch (role, kind) {
        case (_, .pressed): return .press(role)
        case (_, .released): return nil
        }
    }
}
