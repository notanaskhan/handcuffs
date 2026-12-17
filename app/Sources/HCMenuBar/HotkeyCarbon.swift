import Carbon.HIToolbox
import HCAppCore

/// F180 (contract § 0.1; ADR 0036): the task bar's global shortcut through Carbon's hot key API, the only file
/// in the app that imports Carbon (guardrail G-T4). `RegisterEventHotKey` delivers just the registered
/// combination to this app, so it needs no Accessibility or Input Monitoring permission and triggers no prompt.
/// Checked in the CLT 27.3 SDK: HIToolbox CarbonEvents.h:15484 (RegisterEventHotKey), :15521
/// (UnregisterEventHotKey), kEventHotKeyPressed = 5; not deprecated. Since macOS 15 an Option-only shortcut is
/// refused by the system (Apple Developer Forums thread 763878); `Hotkey.validate` requires ⌘ or ⌃ anyway.
/// Carbon calls the handler on the main thread (the application event target).
final class CarbonHotkeyRegistrar: HotkeyRegistrar {
    let api = HotkeyAPI.carbonRegisterEventHotKey
    private var hotKey: EventHotKeyRef?
    private var handler: EventHandlerRef?
    fileprivate var onPress: (() -> Void)?

    func register(_ spec: HotkeySpec, onPress: @escaping () -> Void) -> Bool {
        installHandler()
        let id = EventHotKeyID(signature: OSType(0x6863_7462), id: 1)  // 'hctb'
        var ref: EventHotKeyRef?
        let status = RegisterEventHotKey(
            spec.keyCode, spec.modifiers.rawValue, id, GetApplicationEventTarget(), 0, &ref)
        guard status == noErr, let ref else { return false }
        hotKey = ref
        self.onPress = onPress
        return true
    }

    func unregister() {
        if let hotKey { UnregisterEventHotKey(hotKey) }
        hotKey = nil
        onPress = nil
    }

    private func installHandler() {
        guard handler == nil else { return }
        var type = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(
            GetApplicationEventTarget(),
            { _, _, userData in
                guard let userData else { return OSStatus(eventNotHandledErr) }
                Unmanaged<CarbonHotkeyRegistrar>.fromOpaque(userData).takeUnretainedValue().onPress?()
                return noErr
            }, 1, &type, me, &handler)
    }
}
