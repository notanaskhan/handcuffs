import Foundation
import HCProtocol

/// F180 (app channel v1.1, ADR 0036): the per-task brain → app messages and the task id rule.
/// `progress` carries a verb, an event kind and the target's own label (≤ 80 Unicode scalars, or null when the
/// brain withheld it); `result` carries enums and counts, and (1.7) only with `cancelled` + `needs_answer` an
/// optional `question`: the planner's ask text, 1…200 Unicode scalars, no control or format character. Every
/// string here is untrusted for display: the bar shows it only through `AppText.sanitise` inside fixed
/// templates (TaskLines).
extension AppChannelCodec {
    public static let labelMax = 80
    public static let countMax: Int64 = 999
    public static let questionMax = 200

    public enum Verb: String, Sendable, Equatable, CaseIterable {
        case tap, put, keys, scroll, pick, find, launch, wait, look, ask, say, done, fail
        case file, integration  // 1.17: a files-tool step (ADR 0079), a calendar / reminders / contacts step
    }

    public enum Kind: String, Sendable, Equatable, CaseIterable {
        case wouldDo = "would_do"
        case wouldAsk = "would_ask"
        case wouldHeadsUp = "would_heads_up"
        case acting, asking  // F120 (1.4): a Live act written; a Live decision waiting for the user
        case denied
        case failed  // chrome-typing (1.8): an `acting` step the app couldn't do, sent again (same step)
        case paused  // vision-p2 (1.11): the user is using the Mac; the computer-use loop yielded
    }

    public enum Outcome: String, Sendable, Equatable, CaseIterable {
        case done, partial, failed, stopped, cancelled
    }

    public enum Reason: String, Sendable, Equatable, CaseIterable {
        case confirmUnavailable = "confirm_unavailable"
        case needsAnswer = "needs_answer"
        case gaveUp = "gave_up"
        case nothingPlanned = "nothing_planned"
        case allDenied = "all_denied"
        case busy
        case badTask = "bad_task"
        case unknownApp = "unknown_app"
        case notTrusted = "not_trusted"
        case unreachable
        case selfTarget = "self_target"
        case noPlanner = "no_planner"
        case plannerFailed = "planner_failed"
        case rules, claimed
        case clientLost = "client_lost"
        case vision
        case `internal`
        case declined  // F153 (1.4): only with `cancelled`
        case confirmTimeout = "confirm_timeout"
        case replaced  // F185 (app channel 1.3): only with outcome `stopped`
        case launchFailed = "launch_failed"  // 1.7: a launch the client failed (not a gate denial)
        case stepsFailed = "steps_failed"  // 1.7: the steps failed in the app (not gate denials)
        case noWindow = "no_window"  // 1.9 (reach-any): no window came, even after a reopen
        case replyCutOff = "reply_cut_off"  // 1.10 (interact): the planner's reply stopped part way
        case replyUnreadable = "reply_unreadable"  // 1.10: its lines couldn't run (unparsed or prose)
    }

    public struct Progress: Sendable, Equatable {
        public let task: String
        public let agent: String
        public let app: String
        public let step: Int
        public let verb: Verb
        public let kind: Kind
        public let label: String?
    }

    public struct TaskResult: Sendable, Equatable {
        public let task: String
        public let agent: String
        public let outcome: Outcome
        public let reason: Reason?
        public let planned: Int
        public let denied: Int
        /// 1.7: the planner's question, only with `cancelled` + `needs_answer`; nil when the key is absent.
        public var question: String? = nil
        /// 1.7: the app a failed launch meant, only with `failed` + `launch_failed`; nil when absent.
        public var appName: String? = nil
        /// 1.13 (launch v0.1): the model's closing sentence, only with `done` / `partial`; untrusted model text,
        /// display and speech only, never logged.
        public var answer: String? = nil
    }

    /// `tsk_` + 16…32 ASCII letters or digits.
    public static func isTaskID(_ id: String) -> Bool {
        let bytes = Array(id.utf8)
        guard bytes.count >= 20, bytes.count <= 36, id.hasPrefix("tsk_") else { return false }
        return bytes.dropFirst(4).allSatisfy {
            (0x30...0x39).contains($0) || (0x41...0x5A).contains($0) || (0x61...0x7A).contains($0)
        }
    }

    static func isAgentID(_ id: String) -> Bool {
        let bytes = Array(id.utf8)
        guard id.hasPrefix("agt_"), bytes.count > 4, bytes.count <= 68 else { return false }
        return bytes.dropFirst(4).allSatisfy {
            (0x30...0x39).contains($0) || (0x41...0x5A).contains($0) || (0x61...0x7A).contains($0)
                || $0 == 0x5F
                || $0 == 0x2D
        }
    }

    static func ids(_ fields: JSONObject, _ what: String) throws(Invalid) -> (String, String) {
        guard case .string(let task) = fields["task"], isTaskID(task) else {
            throw Invalid(what: "\(what).task")
        }
        guard case .string(let agent) = fields["agent"], isAgentID(agent) else {
            throw Invalid(what: "\(what).agent")
        }
        return (task, agent)
    }

    static func int(_ value: JSONValue?, _ range: ClosedRange<Int64>, _ what: String) throws(Invalid) -> Int {
        guard case .int(let number) = value, range.contains(number) else { throw Invalid(what: what) }
        return Int(number)
    }

    static func progress(_ body: JSONValue) throws(Invalid) -> Progress {
        let fields = try object(
            body, keys: ["agent", "app", "kind", "label", "step", "task", "verb"], "progress")
        let (task, agent) = try ids(fields, "progress")
        let app = try text(fields["app"], "progress.app")
        guard app.utf8.allSatisfy({ isBundleByte($0) }) else { throw Invalid(what: "progress.app") }
        let step = try int(fields["step"], 1...countMax, "progress.step")
        guard case .string(let rawVerb) = fields["verb"], let verb = Verb(rawValue: rawVerb) else {
            throw Invalid(what: "progress.verb")
        }
        guard case .string(let rawKind) = fields["kind"], let kind = Kind(rawValue: rawKind) else {
            throw Invalid(what: "progress.kind")
        }
        var label: String?
        switch fields["label"] {
        case .null?: label = nil
        case .string(let value)? where (1...labelMax).contains(value.unicodeScalars.count): label = value
        default: throw Invalid(what: "progress.label")
        }
        return Progress(task: task, agent: agent, app: app, step: step, verb: verb, kind: kind, label: label)
    }

    static func result(_ body: JSONValue) throws(Invalid) -> TaskResult {
        var keys: Set<String> = ["agent", "denied", "outcome", "planned", "reason", "task"]
        if case .object(let raw) = body {
            for optional in ["question", "app_name", "answer"]
            where raw.members.contains(where: { $0.key == optional }) {
                keys.insert(optional)
            }
        }
        let fields = try object(body, keys: keys, "result")
        let (task, agent) = try ids(fields, "result")
        guard case .string(let rawOutcome) = fields["outcome"], let outcome = Outcome(rawValue: rawOutcome)
        else {
            throw Invalid(what: "result.outcome")
        }
        var reason: Reason?
        switch fields["reason"] {
        case .null?: reason = nil
        case .string(let raw)?:
            guard let known = Reason(rawValue: raw) else { throw Invalid(what: "result.reason") }
            reason = known
        default: throw Invalid(what: "result.reason")
        }
        if reason == .declined || reason == .confirmTimeout, outcome != .cancelled {
            throw Invalid(what: "result.reason")
        }
        if reason == .replaced, outcome != .stopped { throw Invalid(what: "result.reason") }  // F185
        let question = keys.contains("question") ? try question(fields["question"]) : nil
        if question != nil, outcome != .cancelled || reason != .needsAnswer {
            throw Invalid(what: "result.question")
        }
        let appName = keys.contains("app_name") ? try appName(fields["app_name"]) : nil
        if appName != nil, outcome != .failed || reason != .launchFailed {
            throw Invalid(what: "result.app_name")
        }
        let answer = keys.contains("answer") ? try answer(fields["answer"]) : nil
        if answer != nil, outcome != .done && outcome != .partial { throw Invalid(what: "result.answer") }
        return TaskResult(
            task: task, agent: agent, outcome: outcome, reason: reason,
            planned: try int(fields["planned"], 0...countMax, "result.planned"),
            denied: try int(fields["denied"], 0...countMax, "result.denied"), question: question,
            appName: appName, answer: answer)
    }

    /// 1.13: a present `answer` is a string of 1…400 Unicode scalars passing the field check.
    static let answerMax = 400
    static func answer(_ value: JSONValue?) throws(Invalid) -> String {
        guard case .string(let text) = value, (1...answerMax).contains(text.unicodeScalars.count),
            CardText.isClean(text, newlines: false)
        else { throw Invalid(what: "result.answer") }
        return text
    }

    /// 1.7: a present `app_name` is a string of 1…80 Unicode scalars passing the same field check.
    static func appName(_ value: JSONValue?) throws(Invalid) -> String {
        guard case .string(let text) = value, (1...labelMax).contains(text.unicodeScalars.count),
            CardText.isClean(text, newlines: false)
        else { throw Invalid(what: "result.app_name") }
        return text
    }

    /// 1.7: a present `question` is a string of 1…200 Unicode scalars passing confirm_show's field check
    /// (`CardText.isClean`, no newline); null or anything else is refused.
    static func question(_ value: JSONValue?) throws(Invalid) -> String {
        guard case .string(let text) = value, (1...questionMax).contains(text.unicodeScalars.count),
            CardText.isClean(text, newlines: false)
        else { throw Invalid(what: "result.question") }
        return text
    }
}
