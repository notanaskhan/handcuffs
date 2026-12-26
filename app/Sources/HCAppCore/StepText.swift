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
    /// vision-p2 (app channel 1.11): the computer-use loop yielded to the user's own mouse or keyboard.
    public static let paused = "Paused — you're using the Mac"

    /// One step's line. `app` is the app's shown name (nil when unknown); the label comes from the progress.
    public static func line(_ p: AppChannelCodec.Progress, app: String?) -> String {
        let core = phrase(p.verb, label: p.label.map(quoted), app: app.map { AppText.sanitise($0) })
        switch p.kind {
        case .acting: return core.acting
        case .asking: return "Waiting for your OK to \(core.plain)"
        case .wouldDo: return "Would \(core.plain)"
        case .wouldAsk: return "Would ask before it will \(core.plain)"
        case .wouldHeadsUp: return "Would give a heads-up, then \(core.plain)"
        case .denied where readOnly(p.verb): return "Couldn't \(core.plain)"  // interact: never "not allowed"
        case .denied: return "Not allowed: \(core.plain)"
        case .failed: return "Couldn't \(core.plain)"
        case .paused: return paused
        }
    }

    /// interact: verbs that only read, wait or talk. Reading is never "not allowed" (the brain doesn't send
    /// such a line; this is the app's own guard).
    public static func readOnly(_ verb: AppChannelCodec.Verb) -> Bool {
        [.look, .find, .wait, .ask, .say, .done, .fail].contains(verb)
    }

    /// interact: an input step that went through, in the past tense ("Clicked “Search” in Granola"); nil for a
    /// verb that changes nothing in the app.
    public static func did(_ p: AppChannelCodec.Progress, app: String?) -> String? {
        let name = app.map { AppText.sanitise($0) }
        let label = p.label.map(quoted)
        let inApp = name.map { " in \($0)" } ?? ""
        let thing = label.map { $0 + inApp } ?? name ?? "it"
        switch p.verb {
        case .launch: return "Opened \(name ?? "the app")"
        case .tap: return "Clicked \(thing)"
        case .put: return "Typed into \(thing)"
        case .keys: return "Pressed keys\(inApp)"
        case .scroll: return "Scrolled \(thing)"
        case .pick: return "Chose from \(thing)"
        case .file: return "Worked with files"
        case .integration: return "Used your calendar, reminders or contacts"
        default: return nil
        }
    }

    /// interact: the plain form of a step that didn't go through ("type into “Search”"), for the ending.
    public static func missed(_ p: AppChannelCodec.Progress, app: String?) -> String {
        let shown = app.map { AppText.sanitise($0) }
        let label = p.label.map(quoted)
        if p.verb == .put && label == nil { return "type into it" }  // `put focus`: whatever had focus
        return phrase(p.verb, label: label, app: shown).plain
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
        case .file: return ("Working with files…", "work with files")  // 1.17: names are never shown
        case .integration:
            return ("Using your calendar, reminders or contacts…", "use your calendar, reminders or contacts")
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

    /// interact: endings tell the truth. `worked` is the last step that went through (StepText.did) and
    /// `missed` the plain form of a step after it that didn't (StepText.missed), both from the panel's own
    /// lines. With a step that went through, the ending never says "Nothing was done.": it says what worked
    /// and, when one is known, what didn't ("Clicked “Search” in Granola, but couldn't type into it.").
    public static func of(
        _ r: AppChannelCodec.TaskResult, app: String?, worked: String? = nil, missed: String? = nil
    ) -> HumanError {
        let base = plain(r, app: app)
        guard let worked else {
            if let missed, r.reason == .stepsFailed {
                return .init(sentence: "I couldn't \(missed).", detail: base.detail, retry: base.retry)
            }
            return base
        }
        if let missed, unfinished.contains(r.reason) {
            return .init(
                sentence: "\(worked), but couldn't \(missed).", detail: reasonLine(r, base), retry: base.retry
            )
        }
        return .init(sentence: base.sentence, detail: "\(worked); nothing after that ran.", retry: base.retry)
    }

    /// The reasons that mean "the task didn't get to its end" (the ones a missed step explains).
    static let unfinished: Set<AppChannelCodec.Reason?> = [
        .stepsFailed, .gaveUp, .plannerFailed, .replyCutOff, .replyUnreadable, .nothingPlanned, .allDenied,
        .internal, nil,
    ]

    /// The second line under "X worked, but couldn't Y.": why, when it isn't the app's own failure.
    static func reasonLine(_ r: AppChannelCodec.TaskResult, _ base: HumanError) -> String {
        switch r.reason {
        case .replyCutOff?, .replyUnreadable?, .plannerFailed?: return "\(base.sentence) Try again."
        default: return "Try saying it another way."
        }
    }

    static func plain(_ r: AppChannelCodec.TaskResult, app: String?) -> HumanError {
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
        case .replyCutOff?:  // 1.10 (interact)
            return .init(sentence: "The model's reply was cut off.", detail: "\(nothing) Try again.")
        case .replyUnreadable?:
            return .init(
                sentence: "The model's reply had nothing I could run.", detail: "\(nothing) Try again.")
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
