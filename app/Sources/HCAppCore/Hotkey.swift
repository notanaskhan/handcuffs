/// F180 (contract § 0.1, Rev 2 R9; ADR 0036): the task bar's global shortcut.
///
/// The app registers it with Carbon's `RegisterEventHotKey` (HCMenuBar/HotkeyCarbon.swift): the system delivers
/// only that one combination, so no Accessibility or Input Monitoring permission is involved. A shortcut must
/// have ⌘ or ⌃ (macOS 15 refuses Option-only registrations, and it keeps the shortcut off plain typing), must not
/// use Esc (the stop gesture's key) or the push-to-talk key, and must not be ⌘Space or ⌃Space (macOS's own).
/// Refused shortcuts never reach the registrar. Presets only in v1; the validator is ready for a recorder.
public struct HotkeySpec: Sendable, Equatable, Hashable {
    /// Carbon modifier bits (cmdKey, shiftKey, optionKey, controlKey), so the registrar passes them as they are.
    public struct Modifiers: OptionSet, Sendable, Hashable {
        public let rawValue: UInt32
        public init(rawValue: UInt32) { self.rawValue = rawValue }
        public static let command = Modifiers(rawValue: 0x0100)
        public static let shift = Modifiers(rawValue: 0x0200)
        public static let option = Modifiers(rawValue: 0x0800)
        public static let control = Modifiers(rawValue: 0x1000)
    }

    public let keyCode: UInt32
    public let modifiers: Modifiers

    public init(keyCode: UInt32, modifiers: Modifiers) {
        self.keyCode = keyCode
        self.modifiers = modifiers
    }
}

/// The keys no shortcut may take: the stop gesture's key, and the other shortcut's key code (F102: the task
/// bar's for push-to-talk, push-to-talk's for the task bar). Each controller is given the other one's.
public struct ReservedKeys: Sendable, Equatable {
    public static let escKeyCode: UInt32 = 53
    public var pushToTalk: HotkeySpec?
    public var taskBar: HotkeySpec?

    public init(pushToTalk: HotkeySpec? = nil, taskBar: HotkeySpec? = nil) {
        self.pushToTalk = pushToTalk
        self.taskBar = taskBar
    }
}

public enum HotkeyAPI: Sendable, Equatable {
    case carbonRegisterEventHotKey
}

/// F102: the two shortcuts the app registers. The Carbon hot key ID is the role's (signature 'hctb').
public enum HotkeyRole: Sendable, Equatable, Hashable {
    case taskBar
    case pushToTalk

    public var carbonID: UInt32 { self == .taskBar ? 1 : 2 }
}

/// Registers global shortcuts, one per role. The real one is Carbon (HCMenuBar); tests use a recording fake.
/// `onRelease` is nil for the task bar (it ignores key-up); push-to-talk needs it.
public protocol HotkeyRegistrar: AnyObject {
    var api: HotkeyAPI { get }
    func register(
        _ spec: HotkeySpec, id role: HotkeyRole, onPress: @escaping () -> Void, onRelease: (() -> Void)?
    ) -> Bool
    func unregister(id role: HotkeyRole)
}

/// The one setting the app stores: the shortcut, as "keyCode:modifiers" (or "none").
public protocol SettingsStore: AnyObject {
    func string(forKey key: String) -> String?
    func set(_ value: String, forKey key: String)
}

public enum Hotkey {
    public static let defaultsKey = "HCTaskBarHotkey"
    public static let spaceKeyCode: UInt32 = 49
    public static let tKeyCode: UInt32 = 17

    public struct Preset: Sendable, Equatable {
        public let title: String
        public let spec: HotkeySpec?
    }

    public static let defaultSpec = HotkeySpec(keyCode: spaceKeyCode, modifiers: [.control, .option])
    public static let presets: [Preset] = [
        Preset(title: "⌃⌥Space", spec: defaultSpec),
        Preset(
            title: "⌃⌥⌘Space",
            spec: HotkeySpec(keyCode: spaceKeyCode, modifiers: [.control, .option, .command])),
        Preset(title: "⌃⌥⌘T", spec: HotkeySpec(keyCode: tKeyCode, modifiers: [.control, .option, .command])),
        Preset(title: AppText.shortcutNone, spec: nil),
    ]

    public enum Validation: Sendable, Equatable {
        case ok
        case refused(String)
    }

    public static func validate(_ spec: HotkeySpec, reserved: ReservedKeys) -> Validation {
        if spec.keyCode == ReservedKeys.escKeyCode { return .refused(AppText.escIsStop) }
        if let ptt = reserved.pushToTalk, ptt.keyCode == spec.keyCode {
            return .refused(AppText.isPushToTalk)
        }
        if let bar = reserved.taskBar, bar.keyCode == spec.keyCode {
            return .refused(AppText.isTaskBarKey)
        }
        if spec.modifiers.isDisjoint(with: [.command, .control]) {
            return .refused(AppText.needsCommandOrControl)
        }
        if spec.keyCode == spaceKeyCode, spec.modifiers == [.command] || spec.modifiers == [.control] {
            return .refused(AppText.belongsToMacOS)
        }
        return .ok
    }

    public static func encode(_ spec: HotkeySpec?) -> String {
        guard let spec else { return "none" }
        return "\(spec.keyCode):\(spec.modifiers.rawValue)"
    }

    /// nil = "none"; a malformed value is `.failure`.
    public static func decode(_ text: String) -> Result<HotkeySpec?, DecodeError> {
        if text == "none" { return .success(nil) }
        let parts = text.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2, let key = UInt32(parts[0]), let mods = UInt32(parts[1]), key < 128,
            mods & ~UInt32(0x1B00) == 0
        else { return .failure(DecodeError()) }
        return .success(HotkeySpec(keyCode: key, modifiers: HotkeySpec.Modifiers(rawValue: mods)))
    }

    public struct DecodeError: Error, Equatable {}
}
