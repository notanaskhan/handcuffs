import Foundation
import Testing

@testable import HCAppCore

/// F102 test step 3 (contract § 0.2/§ 0.3, Rev 2 R12): the push-to-talk key's rules and lifecycle, beside the
/// task bar's, on one recording registrar. A conflicting key (the stop gesture's Esc, the other shortcut's
/// key code, no ⌘/⌃, macOS's own) is refused in settings and never reaches the registrar.
@Suite struct PushToTalkHotkeyTests {
    static let vKey: UInt32 = 9

    @Test func presetsAndDefault() {
        #expect(PushToTalk.defaultsKey == "HCPushToTalkHotkey")
        #expect(PushToTalk.defaultSpec == HotkeySpec(keyCode: Self.vKey, modifiers: [.control, .option]))
        #expect(PushToTalk.presets.map(\.title) == ["⌃⌥V", "⌃⌥⌘V", "⌃⌥⌘M", AppText.shortcutNone])
        #expect(PushToTalk.presets.last?.spec == nil)
    }

    @Test func escWithAnyModifiersIsTheStopGesture() {  // mutant 15
        for mods: HotkeySpec.Modifiers in [[], [.control], [.control, .option], [.command, .shift]] {
            let spec = HotkeySpec(keyCode: ReservedKeys.escKeyCode, modifiers: mods)
            #expect(
                Hotkey.validate(spec, reserved: ReservedKeys(taskBar: Hotkey.defaultSpec))
                    == .refused(AppText.escIsStop))
        }
    }

    @Test func theTaskBarKeyCodeIsRefusedForPushToTalkAndBack() {  // V8
        let taskBarOnV = HotkeySpec(keyCode: Self.vKey, modifiers: [.control, .option, .command])
        #expect(
            Hotkey.validate(PushToTalk.defaultSpec, reserved: ReservedKeys(taskBar: taskBarOnV))
                == .refused(AppText.isTaskBarKey))
        #expect(
            Hotkey.validate(taskBarOnV, reserved: ReservedKeys(pushToTalk: PushToTalk.defaultSpec))
                == .refused(AppText.isPushToTalk))
    }

    @Test func noCommandOrControlAndMacOSKeysAreRefused() {
        let reserved = ReservedKeys(taskBar: Hotkey.defaultSpec)
        for mods: HotkeySpec.Modifiers in [[], [.option], [.option, .shift], [.shift]] {
            #expect(
                Hotkey.validate(HotkeySpec(keyCode: Self.vKey, modifiers: mods), reserved: reserved)
                    == .refused(AppText.needsCommandOrControl))
        }
        #expect(
            Hotkey.validate(
                HotkeySpec(keyCode: Hotkey.spaceKeyCode, modifiers: [.control]), reserved: .init())
                == .refused(AppText.belongsToMacOS))
    }

    @Test func everyPushToTalkPresetWorksWithEveryTaskBarPreset() {
        for bar in Hotkey.presets {
            for ptt in PushToTalk.presets {
                if let spec = ptt.spec {
                    #expect(Hotkey.validate(spec, reserved: ReservedKeys(taskBar: bar.spec)) == .ok)
                }
                if let spec = bar.spec {
                    #expect(Hotkey.validate(spec, reserved: ReservedKeys(pushToTalk: ptt.spec)) == .ok)
                }
            }
        }
    }

    final class Pair {
        let registrar = FakeRegistrar()
        let store = FakeSettings()
        var bar: HotkeyController!
        var ptt: HotkeyController!
        var pressed = 0
        var released = 0
        var barSpec: HotkeySpec?

        init(fakeTaskBar: HotkeySpec? = nil) {
            bar = HotkeyController(
                registrar: registrar, store: store, role: .taskBar,
                reserved: { [unowned self] in ReservedKeys(pushToTalk: self.ptt?.spec) }, onPress: {})
            ptt = HotkeyController(
                registrar: registrar, store: store, role: .pushToTalk,
                reserved: { [unowned self] in ReservedKeys(taskBar: fakeTaskBar ?? self.bar.spec) },
                onPress: { [unowned self] in pressed += 1 }, onRelease: { [unowned self] in released += 1 })
        }

        func start() {
            bar.start()
            ptt.start()
        }
    }

    @Test func startRegistersBothWithPressAndReleaseForPushToTalk() {  // step 3, R12
        let pair = Pair()
        pair.start()
        #expect(pair.registrar.active[.taskBar] == Hotkey.defaultSpec)
        #expect(pair.registrar.active[.pushToTalk] == PushToTalk.defaultSpec)
        #expect(pair.ptt.status == .active(PushToTalk.defaultSpec))
        pair.registrar.presses[.pushToTalk]?()
        pair.registrar.releases[.pushToTalk]?()
        #expect(pair.pressed == 1 && pair.released == 1)
        #expect(pair.registrar.releases[.taskBar] == nil)  // the task bar ignores releases
    }

    @Test func changingOrClearingPushToTalkKeepsTheTaskBarKey() {  // R12, mutant 26
        let pair = Pair()
        pair.start()
        #expect(pair.ptt.choose(PushToTalk.presets[2].spec) == nil)
        #expect(pair.registrar.active[.taskBar] == Hotkey.defaultSpec)
        #expect(pair.registrar.presses[.taskBar] != nil)
        #expect(pair.registrar.active[.pushToTalk] == PushToTalk.presets[2].spec)
        #expect(pair.ptt.choose(nil) == nil)
        #expect(
            pair.registrar.active[.pushToTalk] == nil && pair.registrar.active[.taskBar] == Hotkey.defaultSpec
        )
        #expect(pair.store.values[PushToTalk.defaultsKey] == "none")
        #expect(pair.bar.choose(Hotkey.presets[1].spec) == nil)
        #expect(pair.registrar.active[.pushToTalk] == nil)
    }

    @Test func quitUnregistersBoth() {  // mutant 26
        let pair = Pair()
        pair.start()
        pair.bar.quit()
        pair.ptt.quit()
        #expect(pair.registrar.active.isEmpty)
        #expect(pair.registrar.log.suffix(2) == ["unregister", "unregister ptt"])
    }

    @Test func aConflictingKeyIsRefusedInSettingsAndNeverRegistered() {  // step 3
        let taskBarOnV = HotkeySpec(keyCode: Self.vKey, modifiers: [.control, .option, .command])
        let pair = Pair(fakeTaskBar: taskBarOnV)
        pair.bar.start()
        // The default ⌃⌥V conflicts with the (fake) task bar key: none, never a reserved key.
        pair.ptt.start()
        #expect(pair.ptt.status == .off && pair.registrar.active[.pushToTalk] == nil)
        #expect(pair.ptt.choose(PushToTalk.presets[1].spec) == AppText.isTaskBarKey)
        #expect(!pair.registrar.log.contains("register ptt \(Hotkey.encode(PushToTalk.presets[1].spec))"))
        #expect(
            pair.ptt.choose(HotkeySpec(keyCode: ReservedKeys.escKeyCode, modifiers: [.control]))
                == AppText.escIsStop)
        #expect(pair.ptt.choose(PushToTalk.presets[2].spec) == nil)  // ⌃⌥⌘M: another key code, fine
    }

    @Test func aTamperedStoredKeyFallsBackToTheDefault() {
        for stored in ["53:4096", "9:2048", "0:4096", "garbage", "49:6144"] {
            let pair = Pair()
            pair.store.values[PushToTalk.defaultsKey] = stored
            pair.start()
            #expect(pair.ptt.status == .active(PushToTalk.defaultSpec), "\(stored)")
            #expect(pair.ptt.notice == AppText.shortcutReset, "\(stored)")
        }
        let none = Pair()
        none.store.values[PushToTalk.defaultsKey] = "none"
        none.start()
        #expect(none.ptt.status == .off && none.ptt.notice == nil)
    }

    @Test func onlyTheTwoShortcutKeysAreEverStored() {
        let pair = Pair()
        pair.start()
        _ = pair.ptt.choose(PushToTalk.presets[1].spec)
        _ = pair.bar.choose(Hotkey.presets[2].spec)
        #expect(Set(pair.store.writes) == [PushToTalk.defaultsKey, Hotkey.defaultsKey])
    }

    @Test func menuRowsPerRole() {
        let pair = Pair()
        pair.start()
        #expect(pair.ptt.menuRows.map(\.title) == PushToTalk.presets.map(\.title))
        #expect(pair.ptt.menuRows.filter(\.checked).map(\.title) == ["⌃⌥V"])
        pair.registrar.refuse = [.pushToTalk]
        _ = pair.ptt.choose(PushToTalk.presets[1].spec)
        #expect(pair.ptt.status == .unavailable(PushToTalk.presets[1].spec!))
    }
}

/// F102 (contract § 0.2, Rev 2 R12): Carbon's hot key events, routed by the EventHotKeyID (signature 'hctb',
/// id 1 = task bar, id 2 = the voice key). Both ignore releases (tap to start); anything else is not ours.
@Suite struct HotkeyDispatchTests {
    @Test func routesByIDAndKind() {  // mutant 1
        let sig = HotkeyDispatch.signature
        #expect(sig == 0x6863_7462)
        #expect(HotkeyDispatch.route(signature: sig, id: 1, kind: .pressed) == .press(.taskBar))
        #expect(HotkeyDispatch.route(signature: sig, id: 1, kind: .released) == nil)
        #expect(HotkeyDispatch.route(signature: sig, id: 2, kind: .pressed) == .press(.pushToTalk))
        #expect(HotkeyDispatch.route(signature: sig, id: 2, kind: .released) == nil)  // tap to start
        #expect(HotkeyDispatch.route(signature: sig, id: 3, kind: .pressed) == nil)
        #expect(HotkeyDispatch.route(signature: 0x1234_5678, id: 1, kind: .pressed) == nil)
        #expect(HotkeyRole.taskBar.carbonID == 1 && HotkeyRole.pushToTalk.carbonID == 2)
        #expect(
            HotkeyDispatch.kind(eventKind: 5) == .pressed && HotkeyDispatch.kind(eventKind: 6) == .released)
        #expect(HotkeyDispatch.kind(eventKind: 7) == nil)
    }
}
