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
    private var speakingQuestion = false  // ADR 0083: the speech is a card's question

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
        // App channel 1.15 (ADR 0086): the brain runs no early step while Housefly talks
        model.onSpeaking = { [weak bar] on in
            MainActor.assumeIsolated { bar?.driver.perform([.send(.speaking(on))]) }
        }
        // ADR 0083: the user's voice cut in
        model.stopSpeech = { [speaker] in MainActor.assumeIsolated { speaker.cutOff() } }
        // ADR 0083: the re-ask is spoken after the transcript that missed has been handled
        model.askAgain = { [weak self] ask in
            DispatchQueue.main.async { self?.speak(ask.again, card: ask.card) }
        }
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
        speak(text)
    }

    /// Speaks `text`; with echo cancellation the user's voice can cut it off (ADR 0083, PTTBargeIn).
    func speak(_ text: String, card: String? = nil) {
        apply(model.speakingStarted(text, card: card))
        speakingQuestion = card != nil
        speaker.speak(text) { [weak self] in
            guard let self else { return }
            self.speakingQuestion = false
            self.apply(self.model.speakingEnded())
        }
    }

    /// ADR 0083 voice confirmation: a card voice may answer is asked out loud while listening is on (the card is
    /// up for a click either way); the next words answer it (PTTCard).
    func askCard(_ ask: VoiceConfirm.Ask) {
        switch model.cardShown(ask) {
        case .question(let text)?: speak(text, card: ask.card)
        case .clickOnly(let text)?: speak(text)  // B2: no echo cancellation, no spoken answer
        case nil: break
        }
    }

    /// The card was answered or closed: a question still being spoken stops.
    func cardGone() {
        if speakingQuestion { speaker.stop() }
    }

    /// A press always wins over Housefly talking: while it speaks the press only cuts it off (barge-in, the model's
    /// `bargeIn`, before the speaker's own end so no echo grace starts); otherwise it toggles listening.
    private func pressed() {
        let captured = bar.workspace.frontmost()  // before anything is shown
        apply(model.press(captured: captured))
        speaker.stop()
    }

    /// The Mac locked or slept: listening off, never back on by itself (PTTModel.systemSuspended).
    func systemSuspended() {
        speaker.stop()
        apply(model.systemSuspended())
    }

    func voice(_ message: AppChannelCodec.BrainMessage) { apply(model.voice(message)) }

    /// The tree is gone. A Stop turns listening off; any other end keeps it on until the next tree is ready
    /// (PTTResume).
    func treeEnded(_ reason: AppChannelCodec.EndReason?, stopIssued: Bool) {
        speaker.stop()
        apply(model.treeEnded(stopped: stopIssued || reason == .stopped))
    }

    /// Every host snapshot: a tree listening waits for is ready (PTTResume).
    func snapshot(_ snapshot: SessionHost.Snapshot) {
        let effects = model.hostChanged(snapshot.phase)
        if !effects.isEmpty { apply(effects) }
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
