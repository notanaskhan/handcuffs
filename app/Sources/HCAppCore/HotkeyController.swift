/// F180 (contract § 3.1, Rev 2 R9): a shortcut's lifecycle. Reads the stored choice once (a malformed or
/// refused value falls back to the default with a fixed notice, and is never registered), validates every
/// change before it reaches the registrar, unregisters the old shortcut before registering a new one, and
/// unregisters on Quit. The only thing it stores is the shortcut itself (its role's defaults key).
///
/// F102 (contract § 0.3, Rev 2 R12): one controller per role (the task bar, push-to-talk) on one registrar.
/// `reserved` is read on every validation, so each sees the other's current key; push-to-talk passes
/// `onRelease`. Changing or clearing one never touches the other's registration.
public final class HotkeyController {
    public enum Status: Sendable, Equatable {
        case active(HotkeySpec)
        case off
        case unavailable(HotkeySpec)  // the system refused it (another app holds it exclusively)
    }

    let registrar: HotkeyRegistrar
    let store: SettingsStore
    let role: HotkeyRole
    let reserved: () -> ReservedKeys
    let onPress: () -> Void
    let onRelease: (() -> Void)?
    public private(set) var status: Status = .off
    public private(set) var notice: String?

    public init(
        registrar: HotkeyRegistrar, store: SettingsStore, role: HotkeyRole = .taskBar,
        reserved: @escaping () -> ReservedKeys, onPress: @escaping () -> Void, onRelease: (() -> Void)? = nil
    ) {
        self.registrar = registrar
        self.store = store
        self.role = role
        self.reserved = reserved
        self.onPress = onPress
        self.onRelease = onRelease
    }

    /// F180's form: the task bar, with fixed reserved keys.
    public convenience init(
        registrar: HotkeyRegistrar, store: SettingsStore, reserved: ReservedKeys = ReservedKeys(),
        onPress: @escaping () -> Void
    ) {
        self.init(
            registrar: registrar, store: store, role: .taskBar, reserved: { reserved }, onPress: onPress)
    }

    var presets: [Hotkey.Preset] { role == .taskBar ? Hotkey.presets : PushToTalk.presets }
    var defaultSpec: HotkeySpec { role == .taskBar ? Hotkey.defaultSpec : PushToTalk.defaultSpec }
    var defaultsKey: String { role == .taskBar ? Hotkey.defaultsKey : PushToTalk.defaultsKey }

    /// The key this controller holds or tried to (nil when off): what the other role must not use.
    public var spec: HotkeySpec? {
        switch status {
        case .active(let spec), .unavailable(let spec): spec
        case .off: nil
        }
    }

    /// At launch: the stored choice, or the default. Until a shortcut recorder exists, only a preset (or "none")
    /// is accepted from storage, so a tampered setting can't register ⌘Q, ⌘C or ⌘⇧3 (security review LOW).
    public func start() {
        var spec: HotkeySpec? = defaultSpec
        if let stored = store.string(forKey: defaultsKey) {
            switch Hotkey.decode(stored) {
            case .success(let decoded):
                let preset = presets.contains { $0.spec == decoded }
                if !preset || decoded.map({ Hotkey.validate($0, reserved: reserved()) != .ok }) == true {
                    notice = AppText.shortcutReset
                } else {
                    spec = decoded
                }
            case .failure:
                notice = AppText.shortcutReset
            }
        }
        // The default itself may conflict (e.g. with the other role's key): then none, never a reserved key.
        if let candidate = spec, Hotkey.validate(candidate, reserved: reserved()) != .ok { spec = nil }
        install(spec)
    }

    /// A menu choice. A refused shortcut changes nothing and returns its fixed reason.
    @discardableResult
    public func choose(_ spec: HotkeySpec?) -> String? {
        if let spec, case .refused(let why) = Hotkey.validate(spec, reserved: reserved()) { return why }
        store.set(Hotkey.encode(spec), forKey: defaultsKey)
        notice = nil
        install(spec)
        return nil
    }

    public func quit() {
        registrar.unregister(id: role)
        status = .off
    }

    private func install(_ spec: HotkeySpec?) {
        registrar.unregister(id: role)
        guard let spec else {
            status = .off
            return
        }
        let registered = registrar.register(spec, id: role, onPress: onPress, onRelease: onRelease)
        status = registered ? .active(spec) : .unavailable(spec)
    }

    /// The menu's submenu rows: one per preset, the active one checked, an unavailable one disabled.
    public var menuRows: [(title: String, checked: Bool, enabled: Bool)] {
        presets.map { preset in
            switch status {
            case .active(let spec): (preset.title, preset.spec == spec, true)
            case .off: (preset.title, preset.spec == nil, true)
            case .unavailable(let spec): (preset.title, false, preset.spec != spec)
            }
        }
    }
}
