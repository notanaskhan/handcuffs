import Testing

@testable import HCAppCore

/// F180 test step 9 (Rev 2 R9): the shortcut's rules and lifecycle on a recording registrar.
@Suite struct HotkeyTests {
    static let esc = ReservedKeys.escKeyCode

    @Test func escWithAnyModifiersIsRefused() {  // M21
        for mods: HotkeySpec.Modifiers in [
            [], [.command], [.control], [.control, .option, .command, .shift],
        ] {
            #expect(
                Hotkey.validate(HotkeySpec(keyCode: Self.esc, modifiers: mods), reserved: .init())
                    == .refused(AppText.escIsStop))
        }
    }

    @Test func thePushToTalkKeyIsRefused() {
        let ptt = HotkeySpec(keyCode: 96, modifiers: [.control])  // F5, a fake F102 setting
        let reserved = ReservedKeys(pushToTalk: ptt)
        #expect(
            Hotkey.validate(HotkeySpec(keyCode: 96, modifiers: [.control, .option]), reserved: reserved)
                == .refused(AppText.isPushToTalk))
        #expect(Hotkey.validate(Hotkey.defaultSpec, reserved: reserved) == .ok)
    }

    @Test func aShortcutNeedsCommandOrControl() {  // M22
        for mods: HotkeySpec.Modifiers in [[], [.shift], [.option], [.option, .shift]] {
            #expect(
                Hotkey.validate(HotkeySpec(keyCode: 17, modifiers: mods), reserved: .init())
                    == .refused(AppText.needsCommandOrControl))
        }
    }

    @Test func macOSOwnShortcutsAreRefused() {
        for mods: HotkeySpec.Modifiers in [[.command], [.control]] {
            #expect(
                Hotkey.validate(HotkeySpec(keyCode: Hotkey.spaceKeyCode, modifiers: mods), reserved: .init())
                    == .refused(AppText.belongsToMacOS))
        }
    }

    @Test func presetsAndDefault() {
        #expect(Hotkey.presets.map(\.title) == ["⌃⌥Space", "⌃⌥⌘Space", "⌃⌥⌘T", AppText.shortcutNone])
        #expect(Hotkey.presets[0].spec == Hotkey.defaultSpec)
        for preset in Hotkey.presets {
            if let spec = preset.spec { #expect(Hotkey.validate(spec, reserved: .init()) == .ok) }
        }
    }

    @Test func encodeDecode() {
        for preset in Hotkey.presets {
            #expect(Hotkey.decode(Hotkey.encode(preset.spec)) == .success(preset.spec))
        }
        for bad in ["", "49", "49:x", "999:4096", "49:1", "-1:4096", "49:4096:1"] {
            #expect(Hotkey.decode(bad) == .failure(Hotkey.DecodeError()), "\(bad)")
        }
    }

    static func controller(
        _ store: FakeSettings, _ registrar: FakeRegistrar = FakeRegistrar(), reserved: ReservedKeys = .init()
    )
        -> HotkeyController
    {
        HotkeyController(registrar: registrar, store: store, reserved: reserved) {}
    }

    @Test(arguments: Hotkey.presets)
    func storedPresetsAreAccepted(_ preset: Hotkey.Preset) {
        let store = FakeSettings()
        store.values[Hotkey.defaultsKey] = Hotkey.encode(preset.spec)
        let registrar = FakeRegistrar()
        let hotkeys = Self.controller(store, registrar)
        hotkeys.start()
        #expect(hotkeys.notice == nil)
        #expect(registrar.registered == (preset.spec.map { [$0] } ?? []))
    }

    @Test func startRegistersTheDefault() {
        let registrar = FakeRegistrar()
        let hotkeys = Self.controller(FakeSettings(), registrar)
        hotkeys.start()
        #expect(registrar.registered == [Hotkey.defaultSpec] && hotkeys.status == .active(Hotkey.defaultSpec))
        #expect(registrar.api == .carbonRegisterEventHotKey)
    }

    /// Security review LOW: a tampered setting must not register ⌘Q, ⌘C or ⌘⇧3 (or any non-preset) until a
    /// recorder exists; only the presets (and "none") are accepted from storage.
    @Test(arguments: ["12:256", "8:256", "20:768", "17:4352", "53:4096", "garbage", "17:2048"])
    func aStoredBadValueIsNeverRegistered(_ stored: String) {
        let store = FakeSettings()
        store.values[Hotkey.defaultsKey] = stored
        let registrar = FakeRegistrar()
        let hotkeys = Self.controller(store, registrar)
        hotkeys.start()
        #expect(registrar.registered == [Hotkey.defaultSpec] && hotkeys.notice == AppText.shortcutReset)
    }

    @Test func aStoredPushToTalkConflictIsNeverRegistered() {
        let store = FakeSettings()
        store.values[Hotkey.defaultsKey] = Hotkey.encode(Hotkey.defaultSpec)
        let registrar = FakeRegistrar()
        let hotkeys = Self.controller(
            store, registrar, reserved: ReservedKeys(pushToTalk: Hotkey.defaultSpec))
        hotkeys.start()
        #expect(hotkeys.notice == AppText.shortcutReset)
        #expect(registrar.registered.isEmpty && hotkeys.status == .off)  // the default conflicts too: none
    }

    @Test func choosingUnregistersFirstAndStoresOnlyTheShortcut() {
        let store = FakeSettings()
        let registrar = FakeRegistrar()
        let hotkeys = Self.controller(store, registrar)
        hotkeys.start()
        #expect(hotkeys.choose(Hotkey.presets[2].spec) == nil)
        #expect(
            registrar.log.suffix(2) == ["unregister", "register \(Hotkey.encode(Hotkey.presets[2].spec))"])
        #expect(Set(store.writes) == [Hotkey.defaultsKey])
        #expect(hotkeys.choose(HotkeySpec(keyCode: Self.esc, modifiers: [.command])) == AppText.escIsStop)
        #expect(registrar.registered.count == 2)  // the refused one never reached the registrar
        hotkeys.choose(nil)
        #expect(hotkeys.status == .off && store.values[Hotkey.defaultsKey] == "none")
    }

    @Test func aTakenShortcutIsUnavailableAndTheMenuSaysSo() {
        let registrar = FakeRegistrar()
        registrar.accept = false
        let hotkeys = Self.controller(FakeSettings(), registrar)
        hotkeys.start()
        #expect(hotkeys.status == .unavailable(Hotkey.defaultSpec))
        #expect(hotkeys.menuRows[0].enabled == false && hotkeys.menuRows[0].checked == false)
    }

    @Test func quitUnregisters() {  // M40
        let registrar = FakeRegistrar()
        let hotkeys = Self.controller(FakeSettings(), registrar)
        hotkeys.start()
        hotkeys.quit()
        #expect(registrar.log.last == "unregister" && hotkeys.status == .off)
    }

    @Test func pressingCallsTheHandler() {
        let registrar = FakeRegistrar()
        var presses = 0
        let hotkeys = HotkeyController(registrar: registrar, store: FakeSettings()) { presses += 1 }
        hotkeys.start()
        registrar.onPress?()
        #expect(presses == 1)
    }
}
