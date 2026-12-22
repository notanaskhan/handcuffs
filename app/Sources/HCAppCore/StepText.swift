/// Graphite (docs/design.md, "Copy"): the step panel's wording. Present continuous while acting ("Opening
/// Chrome…"), plain past tense when done. Only fixed templates: an app's name and a target's label are
/// untrusted and appear through `AppText.sanitise` only, the label in quotes.
public enum StepText {
    public static let thinking = "Thinking…"
    public static let escHint = "esc esc"
    public static let stoppedLine = "Stopped. Nothing else will happen."
    public static let undo = "Undo"
    public static let tryAgain = "Try again"
    public static let listening = "Listening…"

    /// One step's line. `app` is the app's shown name (nil when unknown); the label comes from the progress.
    public static func line(_ p: AppChannelCodec.Progress, app: String?) -> String {
        let core = phrase(p.verb, label: p.label.map(quoted), app: app.map { AppText.sanitise($0) })
        switch p.kind {
        case .acting: return core.acting
        case .asking: return "Waiting for your OK to \(core.plain)"
        case .wouldDo: return "Would \(core.plain)"
        case .wouldAsk: return "Would ask before it will \(core.plain)"
        case .wouldHeadsUp: return "Would give a heads-up, then \(core.plain)"
        case .denied: return "Not allowed: \(core.plain)"
        case .failed: return "Couldn't \(core.plain)"
        }
    }

    /// The line once its step is over (the acting form, without the ellipsis).
    public static func finished(_ line: String) -> String {
        line.hasSuffix("…") ? String(line.dropLast()) : line
    }

    static func quoted(_ label: String) -> String { "“\(AppText.sanitise(label))”" }

    /// The acting form ("Clicking “Send”…") and the plain form ("click “Send”").
    static func phrase(_ verb: AppChannelCodec.Verb, label: String?, app: String?) -> (
        acting: String, plain: String
    ) {
        let inApp = app.map { " in \($0)" } ?? ""
        let thing = label ?? app ?? "it"
        switch verb {
        case .launch:
            let name = app ?? "the app"
            return ("Opening \(name)…", "open \(name)")
        case .tap: return ("Clicking \(thing)…", "click \(thing)")
        case .put: return ("Typing into \(thing)…", "type into \(thing)")
        case .keys: return ("Pressing keys\(inApp)…", "press keys\(inApp)")
        case .scroll: return ("Scrolling \(thing)…", "scroll \(thing)")
        case .pick: return ("Choosing from \(thing)…", "choose from \(thing)")
        case .find: return ("Looking for \(thing)…", "look for \(thing)")
        case .wait: return ("Waiting\(app.map { " for \($0)" } ?? "")…", "wait")
        case .look: return ("Looking\(app.map { " at \($0)" } ?? "")…", "look")
        case .ask: return ("Asking you something…", "ask you something")
        case .say: return ("Saying something…", "say something")
        case .done: return ("Finishing…", "finish")
        case .fail: return ("Giving up…", "give up")
        }
    }

    /// "Done: play lo-fi music on YouTube" from the user's own task text (sanitised; first letter lowered
    /// unless the word looks like a name or an acronym).
    public static func done(task: String) -> String {
        let shown = AppText.sanitise(task, max: 60)
        guard let first = shown.first else { return "Done" }
        let second = shown.dropFirst().first
        let lowered = second.map { $0.isUppercase } == true ? shown : first.lowercased() + shown.dropFirst()
        return "Done: \(lowered)"
    }
}

/// Graphite: errors are one human sentence, plus what did or didn't happen and one suggestion. Never a code;
/// the details stay in the log. Built only from the result's enums and the target app's shown name.
public struct HumanError: Sendable, Equatable {
    public let sentence: String
    public let detail: String
    public let retry: Bool

    public init(sentence: String, detail: String, retry: Bool = true) {
        self.sentence = sentence
        self.detail = detail
        self.retry = retry
    }

    public static let endedEarly = HumanError(
        sentence: "The session ended before the task finished.", detail: "Nothing else will happen.")

    public static func of(_ r: AppChannelCodec.TaskResult, app: String?) -> HumanError {
        let name = app.map { AppText.sanitise($0) }
        let nothing = "Nothing was done."
        switch r.reason {
        case .confirmUnavailable?:
            return .init(sentence: "I couldn't show the confirmation.", detail: nothing)
        case .declined?: return .init(sentence: "You said no.", detail: nothing)
        case .confirmTimeout?: return .init(sentence: "There was no answer in 30 seconds.", detail: nothing)
        case .needsAnswer?:
            if let question = r.question.map({ AppText.sanitise($0) }), !question.isEmpty {
                return .init(sentence: "“\(question)”", detail: "Answer it as a new task.")
            }
            return .init(sentence: "I needed an answer to keep going.", detail: "Try saying a bit more.")
        case .launchFailed?:
            return .init(
                sentence: AppText.couldntOpen(r.appName.map { AppText.sanitise($0) } ?? name),
                detail: "Try again in a moment.")
        case .stepsFailed?: return .init(sentence: AppText.stepsFailed, detail: "Try saying it another way.")
        case .gaveUp?:
            return .init(
                sentence: "I couldn't finish that\(name.map { " in \($0)" } ?? "").",
                detail: "Try saying it another way.")
        case .nothingPlanned?:
            return .init(
                sentence: "I couldn't work out what to do.", detail: "\(nothing) Try saying it another way.")
        case .allDenied?: return .init(sentence: "None of the steps were allowed.", detail: nothing)
        case .busy?:
            return .init(sentence: "I was still busy with another task.", detail: "Try again in a moment.")
        case .badTask?: return .init(sentence: "I couldn't read that task.", detail: "Try typing it again.")
        case .unknownApp?: return .init(sentence: "I don't know that app.", detail: "Pick another app.")
        case .notTrusted?:
            return .init(
                sentence: "I need Accessibility access to act.",
                detail: "Turn it on in System Settings, Privacy & Security.", retry: false)
        case .unreachable?:
            return .init(
                sentence: "I couldn't bring up \(name.map { "\($0)’s" } ?? "the app’s") window.",
                detail: "Try again in a moment.")
        case .noWindow?:  // reach-any (app channel 1.9): asked to reopen, waited, still no window
            return .init(
                sentence: "\(name ?? "The app") didn't open a window.",
                detail: "Open one yourself, then try again.")
        case .selfTarget?:
            return .init(
                sentence: "I can't work in my own windows.", detail: "Pick another app.", retry: false)
        case .noPlanner?:
            return .init(
                sentence: "No model is set up yet.", detail: "Open Model setup… in the menu.", retry: false)
        case .plannerFailed?: return .init(sentence: "The model didn't answer properly.", detail: nothing)
        case .rules?: return .init(sentence: "The safety rules couldn't be loaded.", detail: nothing)
        case .claimed?:
            return .init(
                sentence: "Another agent is using \(name ?? "that app").", detail: "Try again when it's done."
            )
        case .clientLost?:
            return .init(sentence: "I lost the connection to your Mac's apps.", detail: nothing)
        case .vision?:
            return .init(
                sentence: "This model can't see the screen.", detail: "Pick another in Model setup….",
                retry: false)
        case .replaced?: return .init(sentence: "A new task replaced this one.", detail: "", retry: false)
        case .internal?, nil:
            return .init(sentence: "Something went wrong inside handcuffs.", detail: nothing)
        }
    }
}
