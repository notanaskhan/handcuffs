import AppKit
import HCAppCore

/// F102 (ADR 0043): joins push-to-talk's model (HCAppCore) to the task bar, the host, the shared hot key
/// registrar and the microphone permission. All decisions are in PTTModel; this only forwards events. A press
/// captures the frontmost app before the bar is shown, like the task bar's shortcut. Nothing here captures audio
/// (the client does); the only permission request is SystemMicAccess's, on a press.
@MainActor
final class PTTWiring {
    let model: PTTModel
    let bar: TaskBarWiring
    let changed: () -> Void
    private(set) var hotkeys: HotkeyController?

    init(bar: TaskBarWiring, changed: @escaping () -> Void) {
        self.bar = bar
        self.changed = changed
        model = PTTModel(
            bar: bar.model, ids: RandomUtteranceIDs(), mic: SystemMicAccess(),
            scheduler: DispatchScheduler(queue: .main),
            perform: { [weak bar] effects in
                MainActor.assumeIsolated {
                    bar?.driver.perform(effects)
                    bar?.render()
                    changed()
                }
            })
        bar.driver.voice = model
    }

    /// After the task bar's own (Rev 2 R12: on a conflict the task bar keeps its key and this gets none).
    func startHotkey(registrar: HotkeyRegistrar, store: SettingsStore, taskBar: @escaping () -> HotkeySpec?) {
        let hotkeys = HotkeyController(
            registrar: registrar, store: store, role: .pushToTalk,
            reserved: { ReservedKeys(taskBar: taskBar()) },
            onPress: { [weak self] in self?.pressed() }, onRelease: { [weak self] in self?.released() })
        self.hotkeys = hotkeys
        hotkeys.start()
    }

    private func pressed() {
        let captured = bar.workspace.frontmost()  // before anything is shown
        apply(model.press(captured: captured))
    }

    private func released() { apply(model.release()) }

    func voice(_ message: AppChannelCodec.BrainMessage) { apply(model.voice(message)) }

    func treeEnded() { apply(model.treeEnded()) }

    /// A menu choice; changing the key while it is held counts as a release (§ 0.3).
    func choose(_ spec: HotkeySpec?) -> String? {
        apply(model.release())
        return hotkeys?.choose(spec)
    }

    func quit() { hotkeys?.quit() }

    private func apply(_ effects: [TaskBarModel.Effect]) {
        bar.driver.perform(effects)
        bar.render()
        changed()
    }
}
