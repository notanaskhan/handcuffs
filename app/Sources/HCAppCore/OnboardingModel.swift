/// Onboarding (launch.md § P item 3, § V): the first-run walk-through, as a state machine with no AppKit.
/// welcome → what it can do → permissions → speech model → model + key → practice task → done.
///
/// - Every step can be skipped (but the last); while a step isn't done its consequence is shown beside Skip.
/// - Progress is stored after every move (`OnboardingProgress`), so setup resumes after a relaunch.
/// - Permission states are re-read by `refresh()` (the app polls it while the window shows); a read never
///   returns an effect. Asking (`.ask`) and opening System Settings (`.openSettings`) come only from
///   `permissionClicked`, i.e. from the user's click. The practice task is sent only from `tryPractice`, and it
///   goes through the task bar's ordinary submit (the gate, the agent id and the app claim like any task).
@MainActor
public final class OnboardingModel {
    public enum Effect: Sendable, Equatable {
        case show
        case hide
        case ask(Permission)
        case openSettings(Permission)
        case downloadSpeech
        case openModelSetup
        case practice(String)
        case stop
    }

    public enum Practice: Sendable, Equatable {
        case idle
        case starting  // "Try it" clicked; waiting for the bar to send it
        case notSent  // the bar refused it (its own line says why)
        case running(id: String)
        case finished(AppChannelCodec.Outcome)
    }

    public static let practiceTask = "Open Notes and write hello"

    let probe: PermissionProbe
    let store: SettingsStore
    public let launch: LaunchOrigin
    public private(set) var progress: OnboardingProgress
    public private(set) var states: [Permission: PermissionState] = [:]
    public private(set) var help: Permission?
    public private(set) var practice = Practice.idle
    public var speech = SpeechSetupModel.State.unknown
    public var snapshot = SessionHost.Snapshot.initial
    /// The push-to-talk key as the menu shows it ("⌃⌥V"), for the copy.
    public var voiceKey = "⌃⌥V"
    /// The task bar is open or holds a task: "Try it" waits (it never takes over the user's bar).
    public var taskBarBusy = false
    public var onChange: () -> Void = {}

    public init(probe: PermissionProbe, store: SettingsStore, launch: LaunchOrigin) {
        self.probe = probe
        self.store = store
        self.launch = launch
        progress =
            OnboardingProgress(decoding: store.string(forKey: OnboardingProgress.defaultsKey)) ?? .init()
        refresh()
    }

    public var step: OnboardingStep { progress.step }

    /// First launch, or setup was left part way: show it when the app starts.
    public var showAtLaunch: Bool { !progress.finished }

    // --- reads ----------------------------------------------------------------------------------------------

    /// Re-reads every permission (no prompt, no effect). A step that became done stops counting as skipped.
    public func refresh() {
        var read: [Permission: PermissionState] = [:]
        for permission in Permission.allCases { read[permission] = probe.state(permission) }
        let changed = read != states
        states = read
        let before = progress.skipped
        progress.skipped = progress.skipped.filter { !isComplete($0) }
        if progress.skipped != before { save() }
        if changed { onChange() }
    }

    public func state(_ permission: Permission) -> PermissionState { states[permission] ?? .missing }

    public func granted(_ permission: Permission) -> Bool { state(permission) == .granted }

    public var modelReady: Bool {
        guard snapshot.keyIssue == nil else { return false }
        switch snapshot.routing {
        case .saved, .fromFile: return true
        case .unknown, .notSetUp: return false
        }
    }

    public var speechReady: Bool {
        switch speech {
        case .installed, .ready, .unsupported: true
        case .unknown, .offer, .downloading, .failed: false
        }
    }

    public func isComplete(_ step: OnboardingStep) -> Bool {
        switch step {
        case .welcome, .intro, .done: true
        case .permissions: [.accessibility, .inputMonitoring, .screenRecording].allSatisfy(granted)
        case .speech: speechReady
        case .model: modelReady
        case .practice: practice == .finished(.done)
        }
    }

    /// The permissions the user still has to turn on, required ones first (the microphone is optional).
    public var missing: [Permission] { Permission.allCases.filter { !granted($0) } }

    /// "Remove and re-add" help is offered once the user has clicked a permission's button and it still isn't on.
    public func helpOffered(_ permission: Permission) -> Bool {
        guard !granted(permission) else { return false }
        return progress.asked.contains(permission)
            || state(permission) == .missing && permission == .microphone
    }

    /// Why "Try it" can't run now (nil: it can).
    public var practiceBlock: OnboardingBlock? {
        if case .running = practice { return nil }
        if practice == .starting { return nil }
        if !granted(.accessibility) { return .accessibility }
        if !modelReady { return .model }
        switch snapshot.phase {
        case .ready: return taskBarBusy ? .busy : nil
        case .working: return .busy  // never replaces the user's own task
        default: return .starting
        }
    }

    // --- clicks ---------------------------------------------------------------------------------------------

    /// From the menu ("Set up handcuffs…") or at launch. A finished setup starts again from the top.
    public func open() -> [Effect] {
        if progress.finished && progress.step == .done { progress.step = .welcome }
        help = nil
        refresh()
        save()
        return [.show]
    }

    public func close() -> [Effect] {
        save()
        return [.hide]
    }

    /// Continue: only when the step is done. The last step finishes setup and closes the window.
    public func next() -> [Effect] {
        guard isComplete(step) else { return [] }
        return advance()
    }

    public func back() {
        guard let previous = step.previous else { return }
        move(to: previous)
    }

    /// Skip: the consequence was on screen beside the button. Nothing is asked or opened.
    public func skip() -> [Effect] {
        guard step != .done else { return [] }
        if !isComplete(step) { progress.skipped.insert(step) }
        return advance()
    }

    /// A permission row's button. Accessibility, Input Monitoring and Screen Recording: open their System
    /// Settings pane (the app never shows their system prompts: TrustPromptGuardrailTests, HCCaptureTests,
    /// G-T4). Microphone: the system prompt while undetermined, then Settings.
    public func permissionClicked(_ permission: Permission) -> [Effect] {
        let current = state(permission)
        guard current != .granted else { return [] }
        let effect: Effect
        if permission == .microphone && current == .undetermined {
            effect = .ask(.microphone)  // the system prompt (MicAccess's one request); later: Settings
        } else {
            effect = .openSettings(permission)  // the app never prompts for the other three (guardrails)
        }
        progress.asked.insert(permission)
        save()
        onChange()
        return [effect]
    }

    /// Shows or hides the "On in Settings but not ticking?" steps for one row.
    public func toggleHelp(_ permission: Permission) {
        help = help == permission ? nil : permission
        onChange()
    }

    public func downloadSpeechClicked() -> [Effect] {
        switch speech {
        case .offer, .failed: [.downloadSpeech]
        default: []
        }
    }

    public func setUpModelClicked() -> [Effect] { [.openModelSetup] }

    /// "Try it": the practice task goes to the task bar (sent like a typed task).
    public func tryPractice() -> [Effect] {
        guard practiceBlock == nil, practice != .starting else { return [] }
        if case .running = practice { return [] }
        practice = .starting
        onChange()
        return [.practice(Self.practiceTask)]
    }

    /// The bar sent a task while the practice was starting: that is the practice.
    public func sent(id: String) {
        guard practice == .starting else { return }
        practice = .running(id: id)
        onChange()
    }

    /// The bar didn't send it (not ready, a card up, no usable target): its own line says why.
    public func practiceNotSent() {
        guard practice == .starting else { return }
        practice = .notSent
        onChange()
    }

    public func stopClicked() -> [Effect] { [.stop] }

    /// The host's task events: the practice task's result, or its tree ending under it.
    public func task(_ event: TaskEvent) {
        guard case .running(let id) = practice else { return }
        switch event {
        case .brain(.result(let result)) where result.task == id:
            practice = .finished(result.outcome)
        case .treeEnded(_, let stopIssued):
            practice = .finished(stopIssued ? .stopped : .failed)
        default: return
        }
        let before = progress.skipped
        progress.skipped = progress.skipped.filter { !isComplete($0) }
        if before != progress.skipped { save() }
        onChange()
    }

    // --- moves ----------------------------------------------------------------------------------------------

    private func advance() -> [Effect] {
        guard let next = step.next else {
            progress.finished = true
            save()
            onChange()
            return [.hide]
        }
        move(to: next)
        return []
    }

    private func move(to step: OnboardingStep) {
        progress.step = step
        help = nil
        if step == .practice, case .finished(let outcome) = practice, outcome != .done { practice = .idle }
        if practice == .notSent { practice = .idle }
        save()
        onChange()
    }

    private func save() { store.set(progress.encoded, forKey: OnboardingProgress.defaultsKey) }
}

/// Why the practice can't start yet.
public enum OnboardingBlock: Sendable, Equatable {
    case accessibility
    case model
    case starting
    case busy
}
