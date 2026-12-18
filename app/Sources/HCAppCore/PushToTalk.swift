/// F102 (contract § 0.3; ADR 0043): the push-to-talk key, held while speaking. Presets only in v1, all with ⌃
/// and on key codes the task bar's presets don't use (V = 9, M = 46), so every pair of choices is valid.
/// HCInput.ReservedShortcuts lists them too (the agent can never post them); a drift test keeps the two equal.
public enum PushToTalk {
    public static let defaultsKey = "HCPushToTalkHotkey"
    public static let vKeyCode: UInt32 = 9
    public static let mKeyCode: UInt32 = 46

    public static let defaultSpec = HotkeySpec(keyCode: vKeyCode, modifiers: [.control, .option])
    public static let presets: [Hotkey.Preset] = [
        Hotkey.Preset(title: "⌃⌥V", spec: defaultSpec),
        Hotkey.Preset(
            title: "⌃⌥⌘V", spec: HotkeySpec(keyCode: vKeyCode, modifiers: [.control, .option, .command])),
        Hotkey.Preset(
            title: "⌃⌥⌘M", spec: HotkeySpec(keyCode: mKeyCode, modifiers: [.control, .option, .command])),
        Hotkey.Preset(title: AppText.shortcutNone, spec: nil),
    ]
}

/// F102: utterance ids are minted by the app: `utt_` + 20 ASCII letters or digits from the system's
/// cryptographic generator (a valid v1 `utterance_id`). Tests use a counting fake.
public protocol UtteranceIDSource: AnyObject {
    func next() -> String
}

public final class RandomUtteranceIDs: UtteranceIDSource {
    public init() {}

    public func next() -> String {
        var generator = SystemRandomNumberGenerator()
        var id = "utt_"
        for _ in 0..<RandomTaskIDs.length {
            let alphabet = RandomTaskIDs.alphabet
            id.append(alphabet[Int.random(in: 0..<alphabet.count, using: &generator)])
        }
        return id
    }
}

/// F102 (§ 0.6): the microphone permission as the app sees it. The real one (HCMenuBar/MicAccess.swift) is the
/// only place the app asks; it asks only on a push-to-talk press, never at launch.
public enum MicStatus: Sendable, Equatable {
    case granted
    case denied
    case undetermined
}

public protocol MicAccess: AnyObject {
    func status() -> MicStatus
    /// Shows the system prompt; `done` runs on the main queue.
    func request(_ done: @escaping (Bool) -> Void)
}
