import AppKit
import HCAppCore

/// F102 (ADR 0043, ADR 0068 tap to start): joins the voice model (HCAppCore) to the task bar, the host, the shared
/// hot key registrar and the microphone permission. All decisions are in PTTModel; this only forwards events. A
/// press captures the frontmost app first, like the task bar's shortcut; key releases are not listened to (Esc is
/// the client's: its stop tap already sees every key). Nothing here captures audio (the client does); the only
/// permission request is SystemMicAccess's, on a press.
@MainActor
final class PTTWiring {
    let model: PTTModel
    let bar: TaskBarWiring
    let changed: () -> Void
    private(set) var hotkeys: HotkeyController?
    private let speaker = AnswerSpeaker()  // v0.2 spoken answers (PTTSpeak)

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
            onPress: { [weak self] in self?.pressed() })
        self.hotkeys = hotkeys
        hotkeys.start()
    }

    /// v0.2: a task result with an answer, while hands-free is on, is spoken; the mic drops what it hears.
    func result(_ r: AppChannelCodec.TaskResult) {
        guard let text = model.answerToSpeak(r) else { return }
        model.speakingStarted()
        speaker.speak(text) { [weak self] in
            guard let self else { return }
            self.apply(self.model.speakingEnded())
        }
    }

    private func pressed() {
        speaker.stop()  // a press always wins over Atlas talking
        let captured = bar.workspace.frontmost()  // before anything is shown
        apply(model.press(captured: captured))
    }

    func voice(_ message: AppChannelCodec.BrainMessage) { apply(model.voice(message)) }

    func treeEnded() {
        speaker.stop()
        apply(model.treeEnded())
    }

    /// A menu choice. An utterance in progress keeps going (Esc or the end of speech still end it).
    func choose(_ spec: HotkeySpec?) -> String? { hotkeys?.choose(spec) }

    func quit() { hotkeys?.quit() }

    private func apply(_ effects: [TaskBarModel.Effect]) {
        bar.driver.perform(effects)
        bar.render()
        changed()
    }
}
