/// Onboarding copy: short, plain, no jargon. The agent is named through `AgentName` ("Housefly" by default).
extension AppText {
    public static let setUpHandcuffs = "Set up handcuffs…"
    public static let onboardingWindowTitle = "Set up handcuffs"

    static var agent: String { AgentName.current }

    public static func onboardingTitle(_ step: OnboardingStep) -> String {
        switch step {
        case .welcome: "Meet \(agent)"
        case .intro: "Say it, and \(agent) does it"
        case .permissions: "Let \(agent) see and act"
        case .speech: "Download speech"
        case .model: "Choose a model"
        case .practice: "Try a practice task"
        case .done: "You're set"
        }
    }

    public static func onboardingBody(_ step: OnboardingStep, key: String) -> String {
        switch step {
        case .welcome:
            "\(agent) uses your Mac for you: it opens apps, clicks, types and searches when you ask. "
                + "Setup takes about two minutes."
        case .intro:
            "Hold \(key), say what you want, and watch \(agent) do it on screen. Press Esc twice to stop it."
        case .permissions:
            "Each button opens the right page in System Settings. Turn handcuffs on there; the tick appears "
                + "here by itself."
        case .speech:
            "So \(agent) understands your voice. Apple's speech model is downloaded once and runs on this Mac."
        case .model:
            "\(agent) needs an AI model to plan each step. Your API key is kept in your Mac's Keychain."
        case .practice:
            "\(agent) will open Notes and write “hello”. Watch it work. Press Esc twice or click Stop to stop it."
        case .done:
            "Press \(key) and talk. Or choose “Type a task…” from the handcuffs menu."
        }
    }

    public static func onboardingStepLine(_ step: OnboardingStep) -> String {
        "\(step.index + 1) of \(OnboardingStep.allCases.count)"
    }

    public static func permissionTitle(_ permission: Permission) -> String {
        switch permission {
        case .accessibility: "Accessibility"
        case .inputMonitoring: "Input Monitoring"
        case .screenRecording: "Screen Recording"
        case .microphone: "Microphone"
        }
    }

    public static func permissionReason(_ permission: Permission, key: String) -> String {
        switch permission {
        case .accessibility: "So \(agent) can find buttons and fields, and click and type for you. Required."
        case .inputMonitoring:
            "So pressing Esc twice always stops \(agent). Required before it acts for real."
        case .screenRecording: "So \(agent) can see the app it's working in. Required."
        case .microphone: "Only while you use \(key). \(agent) never listens otherwise. Optional."
        }
    }

    /// The Screen Recording disclosure (§ V privacy decision).
    public static var screenDisclosure: String {
        "Screenshots of your screen are sent to Anthropic while \(agent) works. handcuffs' own windows, "
            + "Private mode and password managers are never captured."
    }

    /// What happens if this permission stays off.
    public static func permissionConsequence(_ permission: Permission) -> String {
        switch permission {
        case .accessibility: "Without Accessibility, \(agent) can't click or type anything."
        case .inputMonitoring:
            "Without Input Monitoring, Esc Esc can't stop \(agent), so it only shows what it would do."
        case .screenRecording:
            "Without Screen Recording, \(agent) can't see your screen and gets stuck in most apps."
        case .microphone: "Without the microphone, you type tasks instead of saying them."
        }
    }

    public static let addHint = "Not in the list? Click + at the bottom and choose handcuffs."
    public static let permissionAllow = "Allow…"
    public static let permissionOpenSettings = "Open Settings"
    public static let permissionOn = "On"
    public static let permissionHelpLink = "On in Settings but not ticking?"
    public static let permissionRelaunchNote =
        "macOS may ask you to quit and reopen handcuffs. Your place here is saved."

    /// "Remove and re-add" steps: an old copy of handcuffs can hold the switch while this one is still off.
    public static func permissionHelpSteps(_ permission: Permission) -> [String] {
        [
            "macOS may list an older copy of handcuffs. In System Settings, select every handcuffs entry under "
                + "\(permissionTitle(permission)) and click − to remove it.",
            "Quit handcuffs, then open it from Finder or the Dock, not from a terminal.",
            "Click the button here again and turn handcuffs on.",
        ]
    }

    public static let terminalLaunch =
        "handcuffs was started from a terminal, so macOS gives these permissions to the terminal instead. "
        + "Quit handcuffs and open it from Finder or the Dock."

    public static func onboardingSkipConsequence(_ step: OnboardingStep, missing: [Permission], key: String)
        -> String?
    {
        switch step {
        case .welcome, .intro, .done: nil
        case .permissions:
            missing.filter { $0 != .microphone }.map(permissionConsequence).joined(separator: " ")
        case .speech: "Without it, \(agent) can't understand your voice. You can still type tasks."
        case .model: "Without a model, \(agent) can't do anything. You can set one up later from the menu."
        case .practice: "You can try a task any time: press \(key) and talk."
        }
    }

    public static let onboardingStart = "Get started"
    public static let onboardingContinue = "Continue"
    public static let onboardingBack = "Back"
    public static let onboardingSkip = "Skip"
    public static let onboardingDone = "Done"
    public static let onboardingDownload = "Download"
    public static let onboardingSetUpModel = "Set up model…"
    public static let onboardingTryIt = "Try it"
    public static let onboardingTryAgain = "Try again"

    public static func speechStatus(_ state: SpeechSetupModel.State) -> String {
        switch state {
        case .unknown: "Checking…"
        case .installed, .ready: "Speech is ready."
        case .offer(let name): "\(sanitise(name)) speech model from Apple."
        case .downloading(_, let percent): "Downloading… \(percent)%"
        case .failed: speechDownloadFailed
        case .unsupported: "Speech isn't available for your language yet. You can type tasks instead."
        }
    }

    public static func modelStatus(_ snapshot: SessionHost.Snapshot) -> String {
        let lines = MenuModel.setupLines(snapshot)  // the menu's own lines (never a key)
        return lines.isEmpty ? "No model set up yet." : lines.joined(separator: ". ")
    }

    public static func practiceStatus(
        _ practice: OnboardingModel.Practice, block: OnboardingBlock?, live: Bool
    )
        -> String
    {
        switch practice {
        case .starting, .running: return "\(agent) is working in Notes…"
        case .notSent: return "The practice task didn't start. Try again in a moment."
        case .finished(.done): return "It worked. That's all it takes."
        case .finished(.stopped): return "Stopped. Nothing else will happen."
        case .finished: return "That didn't work this time. You can try again, or skip."
        case .idle: break
        }
        switch block {
        case .accessibility?: return "Turn on Accessibility first."
        case .model?: return "Set up a model first."
        case .starting?: return "\(agent) is starting…"
        case .busy?: return "Finish or stop the current task first."
        case nil:
            return live
                ? "It runs for real in Notes." : "Live is off, so \(agent) only shows what it would do."
        }
    }

    public static func onboardingLeft(_ steps: [OnboardingStep]) -> [String] {
        steps.compactMap { step in
            switch step {
            case .permissions: "Turn on the permissions"
            case .speech: "Download speech"
            case .model: "Set up a model"
            case .welcome, .intro, .practice, .done: nil
            }
        }
    }

    public static let onboardingLeftHeader = "Still to do, any time from the menu (Set up handcuffs…):"
}
