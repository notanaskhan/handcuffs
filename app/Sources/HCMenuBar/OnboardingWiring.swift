import AppKit
import HCAppCore
import HCAppUI

/// Onboarding: joins `OnboardingModel` (HCAppCore) to its window (HCAppUI), the permission reads and asks
/// (SystemPermissions), the speech download (ADR 0065), model setup (F154) and the task bar. Every decision is
/// in the model; this performs its effects, each of which comes from a click:
/// - `.ask` (the microphone only) / `.openSettings`: SystemPermissions (never at launch, never from the poll);
/// - `.downloadSpeech`: the menu's own download (`speech.download()`); `.openModelSetup`: the model setup panel;
/// - `.practice`: the task bar's ordinary submit (gate, agent id and app claim as for any typed task), aimed at
///   Finder so the user's own frontmost app is never the target (refused when Finder isn't running, the bar is
///   open or a task is pending); `.stop`: the menu's Stop (`host.stop()`).
/// The permission poll runs every 0.5 s only while the window shows (docs/design.md "Onboarding").
@MainActor
final class OnboardingWiring {
    static let practiceTarget = "com.apple.finder"
    let model: OnboardingModel
    let panel = OnboardingPanel()
    private let permissions: SystemPermissions
    private let bar: TaskBarWiring
    private let host: SessionHost
    private let speech: SpeechSetupModel
    private let openModelSetup: () -> Void
    private var timer: Timer?
    var voiceKey: () -> String = { "⌃⌥V" }

    init(
        settings: SettingsStore, bar: TaskBarWiring, host: SessionHost, speech: SpeechSetupModel,
        openModelSetup: @escaping () -> Void
    ) {
        permissions = SystemPermissions(mic: SystemMicAccess())
        let info = ProcessInfo.processInfo
        model = OnboardingModel(
            probe: permissions, store: settings,
            launch: LaunchOrigin.detect(parentPID: getppid(), environment: info.environment))
        self.bar = bar
        self.host = host
        self.speech = speech
        self.openModelSetup = openModelSetup
        var actions = OnboardingActions()
        actions.next = { [weak self] in self?.perform(self?.model.next() ?? []) }
        actions.back = { [weak self] in self?.model.back() }
        actions.skip = { [weak self] in self?.perform(self?.model.skip() ?? []) }
        actions.permission = { [weak self] in self?.perform(self?.model.permissionClicked($0) ?? []) }
        actions.help = { [weak self] in self?.model.toggleHelp($0) }
        actions.action = { [weak self] in self?.stepAction() }
        actions.stop = { [weak self] in self?.perform(self?.model.stopClicked() ?? []) }
        panel.actions = actions
        panel.onClose = { [weak self] in self?.closed() }
        model.onChange = { [weak self] in self?.render() }
        // Chained after the step panel's: the practice is the first task the bar sends after "Try it".
        let earlier = bar.driver.onSent
        bar.driver.onSent = { [weak self] message in
            earlier(message)
            if case .task(let id, _, _) = message { self?.model.sent(id: id) }
        }
    }

    /// At launch: only when setup isn't finished (first launch, or left part way).
    func startIfNeeded() {
        guard model.showAtLaunch else { return }
        open()
    }

    /// The menu's "Set up handcuffs…", or the first launch.
    func open() {
        model.voiceKey = voiceKey()
        model.speech = speech.state
        model.snapshot = host.setupSnapshot
        perform(model.open())
        Task { [speech] in await speech.refresh() }  // status only
    }

    func snapshot(_ snapshot: SessionHost.Snapshot) {
        model.snapshot = snapshot
        model.taskBarBusy = bar.renderer.panel.isVisible || bar.model.pending != nil
        render()
    }

    func speechChanged() {
        model.speech = speech.state
        render()
    }

    func task(_ event: TaskEvent) { model.task(event) }

    private func stepAction() {
        switch model.step {
        case .speech: perform(model.downloadSpeechClicked())
        case .model: perform(model.setUpModelClicked())
        case .practice: perform(model.tryPractice())
        default: break
        }
    }

    private func perform(_ effects: [OnboardingModel.Effect]) {
        for effect in effects {
            switch effect {
            case .show:
                panel.render(OnboardingBoard(model))
                panel.present()
                startPolling()
            case .hide:
                stopPolling()
                panel.hide()
            case .ask:  // the model asks only for the microphone
                permissions.askMicrophone { [weak self] in self?.model.refresh() }
            case .openSettings(let permission): permissions.openSettings(permission)
            case .downloadSpeech: Task { [speech] in await speech.download() }  // the click is the consent
            case .openModelSetup: openModelSetup()
            case .practice(let text): practice(text)
            case .stop: host.stop()  // the menu's Stop: writes the stop byte first
            }
        }
        render()
    }

    /// Fills the task bar and submits through its normal path; a refusal shows in the bar and here.
    private func practice(_ text: String) {
        // Never the user's own app, never over an open bar or a pending task (security review MEDIUM/LOW).
        guard let finder = bar.workspace.running().first(where: { $0.bundleID == Self.practiceTarget }),
            !bar.renderer.panel.isVisible, bar.model.pending == nil
        else {
            model.practiceNotSent()
            return
        }
        bar.openFromMenu(captured: finder)
        bar.model.edit(text)
        bar.driver.handle(.submit)
        bar.render()
        model.practiceNotSent()  // a no-op once the bar has sent it
    }

    private func startPolling() {
        guard timer == nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.model.refresh() }
        }
    }

    private func stopPolling() {
        timer?.invalidate()
        timer = nil
    }

    private func closed() {
        stopPolling()
        _ = model.close()
    }

    private func render() {
        guard panel.window.isVisible || timer != nil else { return }
        panel.render(OnboardingBoard(model))
    }
}
