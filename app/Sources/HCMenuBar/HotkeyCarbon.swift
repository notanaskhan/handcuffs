import Carbon.HIToolbox
import HCAppCore

/// F180 (contract § 0.1; ADR 0036): the app's global shortcuts through Carbon's hot key API, the only file in the
/// app that imports Carbon (guardrail G-T4). `RegisterEventHotKey` delivers just the registered combination to
/// this app, so it needs no Accessibility or Input Monitoring permission and triggers no prompt.
/// Checked in the CLT 27.3 SDK: HIToolbox CarbonEvents.h:15484 (RegisterEventHotKey), :15521
/// (UnregisterEventHotKey), kEventHotKeyPressed = 5 (:4693), kEventHotKeyReleased = 6 (:4715), both carrying
/// kEventParamDirectObject as typeEventHotKeyID (:4685, :4707); not deprecated. Since macOS 15 an Option-only
/// shortcut is refused by the system (Apple Developer Forums thread 763878); `Hotkey.validate` requires ⌘ or ⌃.
/// Carbon calls the handler on the main thread (the application event target).
///
/// F102 (ADR 0043, Rev 2 R12): two shortcuts, one per role, and one handler for pressed and released. The handler
/// reads the event's EventHotKeyID and routes it through `HotkeyDispatch` (signature 'hctb', id 1 the task bar,
/// id 2 push-to-talk); anything else is `eventNotHandledErr`. Unregistering one role never touches the other.
final class CarbonHotkeyRegistrar: HotkeyRegistrar {
    let api = HotkeyAPI.carbonRegisterEventHotKey
    private var hotKeys: [HotkeyRole: EventHotKeyRef] = [:]
    private var presses: [HotkeyRole: () -> Void] = [:]
    private var releases: [HotkeyRole: () -> Void] = [:]
    private var handler: EventHandlerRef?

    func register(
        _ spec: HotkeySpec, id role: HotkeyRole, onPress: @escaping () -> Void, onRelease: (() -> Void)?
    ) -> Bool {
        installHandler()
        let id = EventHotKeyID(signature: OSType(HotkeyDispatch.signature), id: role.carbonID)
        var ref: EventHotKeyRef?
        let status = RegisterEventHotKey(
            spec.keyCode, spec.modifiers.rawValue, id, GetApplicationEventTarget(), 0, &ref)
        guard status == noErr, let ref else { return false }
        hotKeys[role] = ref
        presses[role] = onPress
        releases[role] = onRelease
        return true
    }

    func unregister(id role: HotkeyRole) {
        if let ref = hotKeys[role] { UnregisterEventHotKey(ref) }
        hotKeys[role] = nil
        presses[role] = nil
        releases[role] = nil
    }

    fileprivate func handle(_ event: EventRef?) -> OSStatus {
        guard let event, let kind = HotkeyDispatch.kind(eventKind: GetEventKind(event)) else {
            return OSStatus(eventNotHandledErr)
        }
        var id = EventHotKeyID()
        let read = GetEventParameter(
            event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil,
            MemoryLayout<EventHotKeyID>.size, nil, &id)
        guard read == noErr, let route = HotkeyDispatch.route(signature: id.signature, id: id.id, kind: kind)
        else { return OSStatus(eventNotHandledErr) }
        switch route {
        case .press(let role): presses[role]?()
        case .release(let role): releases[role]?()
        }
        return noErr
    }

    private func installHandler() {
        guard handler == nil else { return }
        var types = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(
            GetApplicationEventTarget(),
            { _, event, userData in
                guard let userData else { return OSStatus(eventNotHandledErr) }
                return Unmanaged<CarbonHotkeyRegistrar>.fromOpaque(userData).takeUnretainedValue().handle(
                    event)
            }, types.count, &types, me, &handler)
    }
}
