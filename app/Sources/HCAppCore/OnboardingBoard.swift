/// Onboarding: what the window shows now, as plain strings and flags (HCAppUI only draws it).
public struct OnboardingBoard: Sendable, Equatable {
    public struct Row: Sendable, Equatable {
        public let permission: Permission
        public let title: String
        public let reason: String
        public let note: String?
        public let on: Bool
        public let button: String?
        /// The accent button: the first permission still to do.
        public let primary: Bool
        public let helpLink: String?
        public let helpSteps: [String]
    }

    public let step: OnboardingStep
    public let stepLine: String
    public let tile: TileState
    public let title: String
    public let body: String
    public let banner: String?
    public let rows: [Row]
    public let status: String?
    /// The step's own button ("Download", "Set up model…", "Try it") and whether it can be clicked.
    public let action: String?
    public let actionEnabled: Bool
    public let stopVisible: Bool
    public let backVisible: Bool
    public let primary: String
    public let primaryEnabled: Bool
    public let skip: String?
    public let consequence: String?
    public let keys: [String]
    public let left: [String]

    @MainActor
    public init(_ model: OnboardingModel) {
        let step = model.step
        let key = model.voiceKey
        self.step = step
        stepLine = AppText.onboardingStepLine(step)
        title = AppText.onboardingTitle(step)
        body = AppText.onboardingBody(step, key: key)
        keys = step == .intro || step == .done ? key.map { String($0) } : []
        backVisible = step != .welcome
        let complete = model.isComplete(step)
        primary =
            switch step {
            case .welcome: AppText.onboardingStart
            case .done: AppText.onboardingDone
            default: AppText.onboardingContinue
            }
        primaryEnabled = complete
        skip = complete || step == .done ? nil : AppText.onboardingSkip
        consequence =
            complete ? nil : AppText.onboardingSkipConsequence(step, missing: model.missing, key: key)
        banner = step == .permissions && model.launch == .terminal ? AppText.terminalLaunch : nil
        rows = step == .permissions ? Self.rows(model, key: key) : []
        left = step == .done ? AppText.onboardingLeft(model.progress.skipped.sorted()) : []
        var tile = TileState.idle
        var status: String?
        var action: String?
        var actionEnabled = false
        var stopVisible = false
        switch step {
        case .speech:
            status = AppText.speechStatus(model.speech)
            if case .offer = model.speech { action = AppText.onboardingDownload }
            if case .failed = model.speech { action = AppText.onboardingTryAgain }
            actionEnabled = action != nil
            if case .downloading = model.speech { tile = .thinking }
        case .model:
            status = AppText.modelStatus(model.snapshot)
            action = AppText.onboardingSetUpModel
            actionEnabled = true
        case .practice:
            let block = model.practiceBlock
            status = AppText.practiceStatus(model.practice, block: block, live: model.snapshot.mode == .live)
            switch model.practice {
            case .starting, .running:
                stopVisible = true
                tile = .acting
            case .finished(.done):
                tile = .done
            case .finished(.stopped):
                tile = .stopped
                action = AppText.onboardingTryAgain
            case .finished, .notSent:
                action = AppText.onboardingTryAgain
            case .idle:
                action = AppText.onboardingTryIt
            }
            actionEnabled = action != nil && block == nil
        case .done:
            tile = .done
        case .welcome, .intro, .permissions:
            break
        }
        self.tile = tile
        self.status = status
        self.action = action
        self.actionEnabled = actionEnabled
        self.stopVisible = stopVisible
    }

    @MainActor
    static func rows(_ model: OnboardingModel, key: String) -> [Row] {
        let next = model.missing.first
        return Permission.allCases.map { permission in
            let on = model.granted(permission)
            let asked = model.progress.asked.contains(permission)
            let button: String?
            if on {
                button = nil
            } else if permission == .microphone {
                button =
                    model.state(.microphone) == .undetermined
                    ? AppText.permissionAllow : AppText.permissionOpenSettings
            } else {
                button = AppText.permissionOpenSettings
            }
            var notes: [String] = []
            if permission == .screenRecording { notes.append(AppText.screenDisclosure) }
            if !on && permission != .microphone { notes.append(AppText.addHint) }
            if !on && asked && permission != .accessibility && permission != .microphone {
                notes.append(AppText.permissionRelaunchNote)
            }
            let offered = model.helpOffered(permission)
            return Row(
                permission: permission, title: AppText.permissionTitle(permission),
                reason: AppText.permissionReason(permission, key: key),
                note: notes.isEmpty ? nil : notes.joined(separator: " "), on: on, button: button,
                primary: permission == next, helpLink: offered ? AppText.permissionHelpLink : nil,
                helpSteps: offered && model.help == permission ? AppText.permissionHelpSteps(permission) : [])
        }
    }
}
