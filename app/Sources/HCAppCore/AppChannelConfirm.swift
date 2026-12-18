import Foundation
import HCProtocol

/// F153 (app channel v1.3, ADR 0053): the confirmation pop-up on the app channel.
///
/// - brain → app `confirm_show`: one card. Its trusted fields (the action line, the why lines, the launch bundle
///   id, the agent id, the app's bundle id, counts, tier and time limit) are pattern-checked here; its untrusted
///   fields (agent and app names, the target label, the text) arrive pre-escaped by the brain and are refused
///   if a control, format, bidi, separator, private-use or unassigned character is still in them (`CardText`).
///   A refused card is never shown: the line is invalid like any other (the tree is stopped, fail closed).
/// - brain → app `confirm_close{card, reason}`: the card is over (display only).
/// - app → brain `confirm_view{card, shown|hidden}` and `confirm_reply{card, action_id, decision_id, answer}`:
///   built only by `ConfirmCardModel` (guardrail G-C1). There is no live, arm or consent field anywhere.
extension AppChannelCodec {
    public enum ConfirmTier: String, Sendable, Equatable {
        case must
        case headsUp = "heads_up"
    }

    public enum CloseReason: String, Sendable, Equatable, CaseIterable {
        case approved, now, expiry, declined, timeout, cancelled, stopped, replaced
    }

    public enum ViewState: String, Sendable, Equatable {
        case shown, hidden
    }

    public enum ReplyAnswer: String, Sendable, Equatable, CaseIterable {
        case yes, no, now, cancel, expired
    }

    public struct Why: Sendable, Equatable {
        public let ruleID: String
        public let text: String?
    }

    public struct ConfirmShow: Sendable, Equatable {
        public let card: String
        public let task: String
        public let actionID: String
        public let decisionID: String
        public let tier: ConfirmTier
        public let limitMs: Int
        public let action: String
        public let why: [Why]
        public let moreWhy: Int
        public let launch: String?
        public let agentID: String
        public let agentName: String
        public let bundleID: String
        public let appName: String
        public let target: String
        public let text: String
        public let lines: Int
        public let chars: Int
        public let waiting: Int
    }

    public static let mustLimitMs = 30_000
    public static let headsUpLimitMs = 3_000

    /// `cnf_` + exactly 20 ASCII letters or digits.
    public static func isCardID(_ id: String) -> Bool {
        let bytes = Array(id.utf8)
        guard bytes.count == 24, id.hasPrefix("cnf_") else { return false }
        return bytes.dropFirst(4).allSatisfy { isAlnum($0) }
    }

    static func isAlnum(_ b: UInt8) -> Bool {
        (0x30...0x39).contains(b) || (0x41...0x5A).contains(b) || (0x61...0x7A).contains(b)
    }

    /// `act_` / `dec_` + 1…64 of A-Z a-z 0-9 _ -.
    static func isPrefixedID(_ id: String, _ prefix: String) -> Bool {
        let bytes = Array(id.utf8)
        guard id.hasPrefix(prefix), bytes.count > prefix.utf8.count, bytes.count <= prefix.utf8.count + 64
        else {
            return false
        }
        return bytes.dropFirst(prefix.utf8.count).allSatisfy { isAlnum($0) || $0 == 0x5F || $0 == 0x2D }
    }

    /// The action line's own pattern (`[a-z]+( [a-z0-9+()]+)*`, at most 200), ASCII only.
    static func isActionLine(_ line: String) -> Bool {
        let words = line.split(separator: " ", omittingEmptySubsequences: false)
        guard line.utf8.count <= 200, let first = words.first, !first.isEmpty else { return false }
        guard first.utf8.allSatisfy({ (0x61...0x7A).contains($0) }) else { return false }
        return words.dropFirst().allSatisfy { word in
            !word.isEmpty
                && word.utf8.allSatisfy {
                    (0x61...0x7A).contains($0) || (0x30...0x39).contains($0) || $0 == 0x2B || $0 == 0x28
                        || $0 == 0x29
                }
        }
    }

    /// `[a-z_]+\.[a-z0-9_]+`.
    static func isRuleID(_ id: String) -> Bool {
        let parts = id.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 2, !parts[0].isEmpty, !parts[1].isEmpty else { return false }
        return parts[0].utf8.allSatisfy { (0x61...0x7A).contains($0) || $0 == 0x5F }
            && parts[1].utf8.allSatisfy {
                (0x61...0x7A).contains($0) || (0x30...0x39).contains($0) || $0 == 0x5F
            }
    }

    /// A plain reverse-DNS id, lowercase (`[a-z0-9-]+(\.[a-z0-9-]+)+`).
    static func isLaunchID(_ id: String) -> Bool {
        let parts = id.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count >= 2, id.utf8.count <= 255 else { return false }
        return parts.allSatisfy { part in
            !part.isEmpty
                && part.utf8.allSatisfy {
                    (0x61...0x7A).contains($0) || (0x30...0x39).contains($0) || $0 == 0x2D
                }
        }
    }

    static func confirmShow(_ body: JSONValue) throws(Invalid) -> ConfirmShow {
        let fields = try object(
            body,
            keys: [
                "action", "action_id", "agent", "app", "card", "chars", "decision_id", "launch", "limit_ms",
                "lines",
                "more_why", "target", "task", "text", "tier", "waiting", "why",
            ], "confirm_show")
        guard case .string(let card) = fields["card"], isCardID(card) else {
            throw Invalid(what: "confirm_show.card")
        }
        guard case .string(let task) = fields["task"], isTaskID(task) else {
            throw Invalid(what: "confirm_show.task")
        }
        guard case .string(let actionID) = fields["action_id"], isPrefixedID(actionID, "act_") else {
            throw Invalid(what: "confirm_show.action_id")
        }
        guard case .string(let decisionID) = fields["decision_id"], isPrefixedID(decisionID, "dec_") else {
            throw Invalid(what: "confirm_show.decision_id")
        }
        guard case .string(let rawTier) = fields["tier"], let tier = ConfirmTier(rawValue: rawTier) else {
            throw Invalid(what: "confirm_show.tier")
        }
        let limit = try int(fields["limit_ms"], 0...60_000, "confirm_show.limit_ms")
        guard limit == (tier == .must ? mustLimitMs : headsUpLimitMs) else {
            throw Invalid(what: "confirm_show.limit_ms")
        }
        guard case .string(let action) = fields["action"], isActionLine(action) else {
            throw Invalid(what: "confirm_show.action")
        }
        let why = try whyList(fields["why"])
        var launch: String?
        switch fields["launch"] {
        case .null?: launch = nil
        case .string(let id)? where isLaunchID(id): launch = id
        default: throw Invalid(what: "confirm_show.launch")
        }
        let agent = try object(fields["agent"] ?? .null, keys: ["id", "name"], "confirm_show.agent")
        guard case .string(let agentID) = agent["id"], isAgentID(agentID) else {
            throw Invalid(what: "confirm_show.agent.id")
        }
        let app = try object(fields["app"] ?? .null, keys: ["bundle_id", "name"], "confirm_show.app")
        let bundle = try text(app["bundle_id"], "confirm_show.app.bundle_id")
        guard bundle.utf8.allSatisfy({ isBundleByte($0) }) else {
            throw Invalid(what: "confirm_show.app.bundle_id")
        }
        return ConfirmShow(
            card: card, task: task, actionID: actionID, decisionID: decisionID, tier: tier, limitMs: limit,
            action: action, why: why, moreWhy: try int(fields["more_why"], 0...99, "confirm_show.more_why"),
            launch: launch, agentID: agentID,
            agentName: try untrusted(agent["name"], "confirm_show.agent.name"),
            bundleID: bundle, appName: try untrusted(app["name"], "confirm_show.app.name"),
            target: try untrusted(fields["target"], "confirm_show.target"),
            text: try untrusted(fields["text"], "confirm_show.text", newlines: true),
            lines: try int(fields["lines"], 1...Int64(maxLine), "confirm_show.lines"),
            chars: try int(fields["chars"], 0...Int64(maxLine), "confirm_show.chars"),
            waiting: try int(fields["waiting"], 0...99, "confirm_show.waiting"))
    }

    static func whyList(_ value: JSONValue?) throws(Invalid) -> [Why] {
        guard case .array(let items) = value, items.count <= 4 else {
            throw Invalid(what: "confirm_show.why")
        }
        var out: [Why] = []
        for item in items {
            let fields = try object(item, keys: ["rule_id", "text"], "confirm_show.why")
            guard case .string(let rule) = fields["rule_id"], isRuleID(rule) else {
                throw Invalid(what: "confirm_show.why.rule_id")
            }
            switch fields["text"] {
            case .null?: out.append(Why(ruleID: rule, text: nil))
            case .string(let text)?
            where (1...80).contains(text.utf8.count)
                && text.utf8.allSatisfy({ (0x20...0x7E).contains($0) }):
                out.append(Why(ruleID: rule, text: text))
            default: throw Invalid(what: "confirm_show.why.text")
            }
        }
        return out
    }

    static func untrusted(_ value: JSONValue?, _ what: String, newlines: Bool = false) throws(Invalid)
        -> String
    {
        guard case .string(let string) = value, CardText.isClean(string, newlines: newlines) else {
            throw Invalid(what: what)
        }
        return string
    }

    static func confirmClose(_ body: JSONValue) throws(Invalid) -> (String, CloseReason) {
        let fields = try object(body, keys: ["card", "reason"], "confirm_close")
        guard case .string(let card) = fields["card"], isCardID(card) else {
            throw Invalid(what: "confirm_close.card")
        }
        guard case .string(let raw) = fields["reason"], let reason = CloseReason(rawValue: raw) else {
            throw Invalid(what: "confirm_close.reason")
        }
        return (card, reason)
    }

    static func checkConfirm(_ message: AppMessage) throws(Invalid) {
        switch message {
        case .confirmView(let card, _):
            guard isCardID(card) else { throw Invalid(what: "confirm_view.card") }
        case .confirmReply(let card, let actionID, let decisionID, _):
            guard isCardID(card), isPrefixedID(actionID, "act_"), isPrefixedID(decisionID, "dec_") else {
                throw Invalid(what: "confirm_reply")
            }
        default: break
        }
    }
}
