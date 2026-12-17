/// F180 (contract § 3.1, Rev 2 R9): the shortcut's lifecycle. Reads the stored choice once (a malformed or
/// refused value falls back to the default with a fixed notice, and is never registered), validates every
/// change before it reaches the registrar, unregisters the old shortcut before registering a new one, and
/// unregisters on Quit. The only thing it stores is the shortcut itself (`Hotkey.defaultsKey`).
public final class HotkeyController {
    public enum Status: Sendable, Equatable {
        case active(HotkeySpec)
        case off
        case unavailable(HotkeySpec)  // the system refused it (another app holds it exclusively)
    }

    let registrar: HotkeyRegistrar
    let store: SettingsStore
    let reserved: ReservedKeys
    let onPress: () -> Void
    public private(set) var status: Status = .off
    public private(set) var notice: String?

    public init(
        registrar: HotkeyRegistrar, store: SettingsStore, reserved: ReservedKeys = ReservedKeys(),
        onPress: @escaping () -> Void
    ) {
        self.registrar = registrar
        self.store = store
        self.reserved = reserved
        self.onPress = onPress
    }

    /// At launch: the stored choice, or the default. Until a shortcut recorder exists, only a preset (or "none")
    /// is accepted from storage, so a tampered setting can't register ⌘Q, ⌘C or ⌘⇧3 (security review LOW).
    public func start() {
        var spec: HotkeySpec? = Hotkey.defaultSpec
        if let stored = store.string(forKey: Hotkey.defaultsKey) {
            switch Hotkey.decode(stored) {
            case .success(let decoded):
                let preset = Hotkey.presets.contains { $0.spec == decoded }
                if !preset || decoded.map({ Hotkey.validate($0, reserved: reserved) != .ok }) == true {
                    notice = AppText.shortcutReset
                } else {
                    spec = decoded
                }
            case .failure:
                notice = AppText.shortcutReset
            }
        }
        // The default itself may conflict (e.g. with push-to-talk): then no shortcut, never a reserved key.
        if let candidate = spec, Hotkey.validate(candidate, reserved: reserved) != .ok { spec = nil }
        install(spec)
    }

    /// A menu choice. A refused shortcut changes nothing and returns its fixed reason.
    @discardableResult
    public func choose(_ spec: HotkeySpec?) -> String? {
        if let spec, case .refused(let why) = Hotkey.validate(spec, reserved: reserved) { return why }
        store.set(Hotkey.encode(spec), forKey: Hotkey.defaultsKey)
        notice = nil
        install(spec)
        return nil
    }

    public func quit() {
        registrar.unregister()
        status = .off
    }

    private func install(_ spec: HotkeySpec?) {
        registrar.unregister()
        guard let spec else {
            status = .off
            return
        }
        status = registrar.register(spec, onPress: onPress) ? .active(spec) : .unavailable(spec)
    }

    /// The menu's submenu rows: one per preset, the active one checked, an unavailable one disabled.
    public var menuRows: [(title: String, checked: Bool, enabled: Bool)] {
        Hotkey.presets.map { preset in
            switch status {
            case .active(let spec): (preset.title, preset.spec == spec, true)
            case .off: (preset.title, preset.spec == nil, true)
            case .unavailable(let spec): (preset.title, false, preset.spec != spec)
            }
        }
    }
}
