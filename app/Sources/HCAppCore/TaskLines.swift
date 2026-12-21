/// F180 (contract § 3.4, Rev 2 R1): progress and result messages → display lines, from fixed templates only.
/// The one untrusted string a progress line carries (the target's label) is sanitised and capped like every
/// other untrusted string, and quoted. A result has no free text at all: outcome, reason and counts pick the
/// sentence. In Rehearsal nothing reads "Done": a finished plan says what was planned and that nothing was sent.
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
        case .denied: return "\(p.step). Not allowed: \(what)"
        case .acting: return "\(p.step). Doing: \(what)"
        case .asking: return "\(p.step). Asking you before: \(what)"
        }
    }

    static func takesTarget(_ verb: AppChannelCodec.Verb) -> Bool {
        [.tap, .put, .keys, .scroll, .pick, .find].contains(verb)
    }

    public static func result(_ r: AppChannelCodec.TaskResult, mode: Mode) -> String {
        switch r.outcome {
        case .done:
            return mode == .rehearsal ? AppText.planned(r.planned) : AppText.finished
        case .partial:
            return mode == .rehearsal
                ? AppText.partlyPlanned(r.planned, denied: r.denied)
                : AppText.partlyFinished(denied: r.denied)
        case .stopped:
            return r.reason == .replaced ? AppText.replacedResult : AppText.stopped
        case .cancelled:
            switch r.reason {
            case .needsAnswer?: return AppText.cancelledAnswer
            case .declined?: return AppText.youSaidNo
            case .confirmTimeout?: return AppText.noAnswerInTime
            default: return AppText.cancelledConfirm
            }
        case .failed:
            if r.reason == .busy { return AppText.busyResult }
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
        case .plannerFailed?: "the model didn't answer properly"
        case .rules?: "the safety rules couldn't be loaded"
        case .claimed?: "another agent is using that app"
        case .clientLost?: "the connection to the app was lost"
        case .vision?: "the model can't take images"
        case .replaced?: "a new task replaced it"  // only with `stopped` on the wire (codec rule)
        case .internal?, nil: "something went wrong inside handcuffs"
        }
    }

    public static let ended = AppText.endedEarly
}
