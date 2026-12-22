/// F180: every user-facing string of the task bar, in our own wording (ADR 0036). Untrusted strings (an app's
/// name, an element's label, an agent's name, the user's own earlier task text) only appear through
/// `AppText.sanitise`, inside these fixed templates. There is no free-text summary from the brain: the result
/// line is built here from the outcome, the reason and the counts.
extension AppText {
    public static let typeATask = "Type a task…"
    public static let shortcutMenu = "Task bar shortcut"
    public static let shortcutNone = "None"
    public static let shortcutUnavailable = "That shortcut is taken by another app"
    public static let submit = "Do it"
    public static let noTarget = "Pick an app for the task"
    public static let targetGone = "That app isn't running any more"
    public static let tooLong = "That task is too long (2,000 characters at most)"
    public static let busyRetry = "Busy, try again"
    public static let sending = "Sending…"
    public static let busy = "Busy with a task"
    public static let waitingForLast = "Waiting for the last task — use Stop if it's stuck"
    public static let brainNotRunning = "The brain isn't running"
    public static let quitting = "Quitting…"
    public static let hidden = "(hidden)"
    public static let recentTasks = "Recent tasks"

    public static func placeholder(agent: String?) -> String { "What should \(header(agent: agent)) do?" }

    public static func target(_ app: String) -> String { "In \(sanitise(app))" }

    // --- results (fixed templates; the word "Done" is never used in Rehearsal) ------------------------------

    public static let stopped = "Stopped."
    public static let endedEarly = "The session ended before the task finished."
    public static let cancelledConfirm = "Cancelled: the confirmation couldn't be shown. Nothing was done."
    public static let youSaidNo = "You said no. Nothing was done."  // F153
    public static let noAnswerInTime = "No answer in 30 s. Nothing was done."  // F153
    public static let cancelledAnswer = "Cancelled: the agent needed an answer, and the app can't ask yet."
    public static let theAgent = "The agent"  // 1.7: when the agent's name isn't known

    /// 1.7: the planner's question, from a fixed template; `agent` and `question` are already sanitised.
    public static func asks(agent: String, question: String) -> String {
        "\(agent) asks: “\(question)” — type your answer as a new task."
    }
    /// 1.7: a launch the client failed (not a gate denial); `app` is already sanitised.
    public static func couldntOpen(_ app: String?) -> String { "I couldn't open \(app ?? "the app")." }
    public static let stepsFailed = "I tried, but the steps didn't go through in the app."
    public static let busyResult = "Busy with another task."
    public static let answerCardFirst = "Answer the confirmation first."  // F153

    // --- F185: a new task replaces the running one (contract § 0.6) ----------------------------------------

    public static let stopAndSend = "Stop and send"
    public static let replaceHint = "Sending a new task stops this one."
    public static let replaceNotice = "Your new task will replace the current one."
    public static let replacedResult = "Stopped: replaced by your new task."

    public static func planned(_ steps: Int) -> String {
        "Planned \(steps) \(steps == 1 ? "step" : "steps"). Nothing was sent (Rehearsal)."
    }

    public static func partlyPlanned(_ steps: Int, denied: Int) -> String {
        "Planned \(steps) \(steps == 1 ? "step" : "steps"), \(denied) not allowed. Nothing was sent."
    }

    public static let finished = "Finished."  // Live (F120 later)

    public static func partlyFinished(denied: Int) -> String { "Partly finished: \(denied) not allowed." }
    /// chrome-typing (1.8): `partial` + `steps_failed`: the steps that didn't happen failed in the app.
    public static func partlyFailed(_ failed: Int) -> String {
        "Partly finished: \(failed) \(failed == 1 ? "step" : "steps") didn't go through."
    }

    public static func couldNotDo(_ why: String) -> String { "Could not do it: \(why)" }

    // --- shortcut refusals --------------------------------------------------------------------------------

    public static let escIsStop = "Esc is the stop gesture"
    public static let isPushToTalk = "That key is the voice key"
    public static let needsCommandOrControl = "Add ⌘ or ⌃"
    public static let belongsToMacOS = "That shortcut belongs to macOS"
    public static let shortcutReset = "The saved shortcut wasn't usable, so the default is back"
}
