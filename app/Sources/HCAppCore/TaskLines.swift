/// F180 (contract § 3.4, Rev 2 R1): progress and result messages → display lines, from fixed templates only.
/// The one untrusted string a progress line carries (the target's label) is sanitised and capped like every
/// other untrusted string, and quoted. A result's outcome, reason and counts pick the sentence; its one free
/// text, the planner's question (1.7, only with `cancelled` + `needs_answer`), is sanitised and quoted inside a
/// fixed template, with the agent's display name when the caller knows it. In Rehearsal nothing reads "Done":
/// a finished plan says what was planned and that nothing was sent.
public enum TaskLines {
    public static func phrase(_ verb: AppChannelCodec.Verb) -> String {
        switch verb {
        case .tap: "click"
        case .put: "type into"
        case .keys: "press keys in"
        case .scroll: "scroll"
        case .pick: "pick from"
        case .find: "look for"
        case .launch: "open an app"
        case .wait: "wait"
        case .look: "look"
        case .ask: "ask you something"
        case .say: "say something"
        case .done: "finish"
        case .fail: "give up"
        case .file: "work with files"
        case .integration: "use your calendar, reminders or contacts"
        }
    }

    public static func progress(_ p: AppChannelCodec.Progress) -> String {
        let object =
            p.label.map { " \"\(AppText.sanitise($0))\"" }
            ?? (takesTarget(p.verb) ? " \(AppText.hidden)" : "")
        let what = phrase(p.verb) + object
        switch p.kind {
        case .wouldDo: return "\(p.step). Would \(what)"
        case .wouldAsk: return "\(p.step). Would ask you before: \(what)"
        case .wouldHeadsUp: return "\(p.step). Would give a heads-up before: \(what)"
        case .denied where StepText.readOnly(p.verb): return "\(p.step). Couldn't \(what)"  // interact
        case .denied: return "\(p.step). Not allowed: \(what)"
        case .acting: return "\(p.step). Doing: \(what)"
        case .asking: return "\(p.step). Asking you before: \(what)"
        case .failed: return "\(p.step). Didn't go through: \(what)"
        case .paused: return StepText.paused
        }
    }

    static func takesTarget(_ verb: AppChannelCodec.Verb) -> Bool {
        [.tap, .put, .keys, .scroll, .pick, .find].contains(verb)
    }

    /// 1.13: the model's closing sentence, cleaned for display (untrusted text: never a command), or nil.
    public static func answer(_ r: AppChannelCodec.TaskResult) -> String? {
        guard let raw = r.answer else { return nil }
        let text = AppText.sanitise(raw, max: AppChannelCodec.answerMax)
        return text.isEmpty ? nil : text
    }

    public static func result(_ r: AppChannelCodec.TaskResult, mode: Mode, agent: String? = nil) -> String {
        switch r.outcome {
        case .done:
            if mode == .rehearsal { return AppText.planned(r.planned) }
            return answer(r) ?? AppText.finished  // 1.13 (launch v0.1): Housefly answers back
        case .partial:
            if mode == .rehearsal { return AppText.partlyPlanned(r.planned, denied: r.denied) }
            let line =
                r.reason == .stepsFailed
                ? AppText.partlyFailed(r.denied) : AppText.partlyFinished(denied: r.denied)
            return answer(r).map { "\($0) \(line)" } ?? line
        case .stopped:
            return r.reason == .replaced ? AppText.replacedResult : AppText.stopped
        case .cancelled:
            switch r.reason {
            case .needsAnswer?:
                guard let question = r.question else { return AppText.cancelledAnswer }
                return AppText.asks(
                    agent: agent.map(AppText.sanitise) ?? AppText.theAgent,
                    question: AppText.sanitise(question, max: AppChannelCodec.questionMax))
            case .declined?: return AppText.youSaidNo
            case .confirmTimeout?: return AppText.noAnswerInTime
            default: return AppText.cancelledConfirm
            }
        case .failed:
            if r.reason == .busy { return AppText.busyResult }
            if r.reason == .launchFailed {  // 1.7: one plain sentence, the app's name when known
                return AppText.couldntOpen(
                    r.appName.map { AppText.sanitise($0, max: AppChannelCodec.labelMax) })
            }
            if r.reason == .stepsFailed { return AppText.stepsFailed }
            return AppText.couldNotDo(why(r.reason))
        }
    }

    public static func why(_ reason: AppChannelCodec.Reason?) -> String {
        switch reason {
        case .confirmUnavailable?: "the confirmation couldn't be shown"
        case .declined?: "you said no"
        case .confirmTimeout?: "there was no answer in 30 s"
        case .needsAnswer?: "the agent needed an answer"
        case .gaveUp?: "the agent gave up"
        case .nothingPlanned?: "nothing was planned"
        case .allDenied?: "every step was not allowed"
        case .busy?: "another task was running"
        case .badTask?: "the task couldn't be read"
        case .unknownApp?: "that app isn't known"
        case .notTrusted?: "handcuffs doesn't have Accessibility access — turn it on in System Settings"
        case .unreachable?: "the app's window isn't showing right now — bring it on screen and try again"
        case .selfTarget?: "handcuffs never works in its own windows"
        case .noPlanner?: "no model is set up"
        case .plannerFailed?: "the AI model's reply was cut off or couldn't be read — try again"
        case .rules?: "the safety rules couldn't be loaded"
        case .claimed?: "another agent is using that app"
        case .clientLost?: "the connection to the app was lost"
        case .vision?: "the model can't take images"
        case .launchFailed?: "the app didn't open"
        case .noWindow?: "the app didn't open a window"
        case .replyCutOff?: "the AI model's reply was cut off — try again"
        case .replyUnreadable?: "the AI model's reply had nothing that could run — try again"
        case .stepsFailed?: "the steps didn't go through"
        case .replaced?: "a new task replaced it"  // only with `stopped` on the wire (codec rule)
        case .internal?, nil: "something went wrong inside handcuffs"
        }
    }

    public static let ended = AppText.endedEarly
}
