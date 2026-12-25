import Foundation
import HCProtocol

/// F101: the app side of the app channel (protocol/app/app-channel.schema.json v1.10; brain: hc/app/channel.py).
/// F102 adds `listen` (app → brain) and `mic` / `heard` (brain → app), in AppChannelVoice.swift; F153 the
/// confirmation pop-up's four messages, in AppChannelConfirm.swift.
/// Strict decoding of the brain's messages (`state`, `ended`; F180 adds `progress` and `result`, decoded in
/// AppChannelTask.swift) with HCProtocol's StrictJSON (duplicate keys, floats, bools-as-ints, extra or missing
/// keys all refused); canonical encoding of the app's three (`task`, `stop`, `bye`), byte for byte what the
/// brain's codec writes. No live, arm or consent field anywhere.
public enum AppChannelCodec {
    public static let version: Int64 = 1
    public static let maxLine = 64 * 1024

    public enum Phase: String, Sendable, Equatable, CaseIterable {
        case starting, ready, working, stopping
    }

    public enum EndReason: String, Sendable, Equatable {
        case stopped, quit
        case peerLost = "peer_lost"
        case error
        case liveRefused = "live_refused"  // F120 (1.4): a Live tree whose arm was refused
    }

    /// F120 (1.4): what keeps Live off, on `state` only when set.
    public enum LiveBlock: String, Sendable, Equatable, CaseIterable {
        case stopGesture = "stop_gesture"
        case notTrusted = "not_trusted"
        case unavailable
    }

    /// F188 (1.6): the Sends and Spends labels the brain's gate uses. On the wire: exactly these two bools.
    public struct Labels: Sendable, Equatable {
        public let sends: Bool
        public let spends: Bool

        public init(sends: Bool, spends: Bool) {
            self.sends = sends
            self.spends = spends
        }
    }

    public struct AppInfo: Sendable, Equatable {
        public let bundleID: String
        public let name: String
    }

    public struct State: Sendable, Equatable {
        public let seq: Int64
        public let phase: Phase
        public let mode: Mode
        public let agentID: String
        public let agentName: String
        public let app: AppInfo?
        public var liveBlock: LiveBlock? = nil
        public var labels: Labels? = nil  // F188 (1.6): absent from a 1.5 brain
    }

    public enum BrainMessage: Sendable, Equatable {
        case state(State)
        case ended(EndReason)
        case progress(Progress)
        case result(TaskResult)
        case mic(Mic)
        case heard(Heard)
        case confirmShow(ConfirmShow)  // F153 (1.4)
        case confirmClose(card: String, reason: CloseReason)
    }

    public enum AppMessage: Sendable, Equatable {
        case task(id: String, text: String, app: String)
        /// task-stream (1.12): a `task` with `follows`, the running (or just ended) task this speech continues.
        case followUp(id: String, text: String, app: String, follows: String)
        case stop
        case bye
        case listen(id: String, op: ListenOp, app: String?)
        case confirmView(card: String, state: ViewState)  // F153 (1.4): built only by ConfirmCardModel
        case confirmReply(card: String, actionID: String, decisionID: String, answer: ReplyAnswer)
        case speaking(Bool)  // 1.15 (ADR 0086): Housefly's own voice started or ended
    }

    public struct Invalid: Error, Equatable {
        public let what: String
    }

    // --- decoding (brain → app) -------------------------------------------------------------------------

    public static func decode(_ line: Data) throws(Invalid) -> BrainMessage {
        guard line.count <= maxLine else { throw Invalid(what: "line too long") }
        let value: JSONValue
        do {
            value = try StrictJSON.parse(line)
        } catch {
            throw Invalid(what: "not strict JSON")
        }
        let top = try object(value, keys: ["body", "type", "v"], "message")
        guard case .int(let v) = top["v"], v == version else { throw Invalid(what: "version") }
        guard case .string(let type) = top["type"], let body = top["body"] else {
            throw Invalid(what: "type")
        }
        switch type {
        case "state": return .state(try state(body))
        case "ended":
            let fields = try object(body, keys: ["reason"], "ended")
            guard case .string(let raw) = fields["reason"], let reason = EndReason(rawValue: raw) else {
                throw Invalid(what: "ended.reason")
            }
            return .ended(reason)
        case "progress": return .progress(try progress(body))
        case "result": return .result(try result(body))
        case "mic": return .mic(try mic(body))
        case "heard": return .heard(try heard(body))
        case "confirm_show": return .confirmShow(try confirmShow(body))
        case "confirm_close":
            let (card, reason) = try confirmClose(body)
            return .confirmClose(card: card, reason: reason)
        default: throw Invalid(what: "unknown type")
        }
    }

    static func state(_ body: JSONValue) throws(Invalid) -> State {
        var keys: Set<String> = ["agent", "app", "mode", "phase", "seq"]
        if case .object(let raw) = body {
            for optional in ["live_block", "labels"] where raw.members.contains(where: { $0.key == optional })
            {
                keys.insert(optional)
            }
        }
        let hasBlock = keys.contains("live_block")
        let fields = try object(body, keys: keys, "state")
        let labels = keys.contains("labels") ? try stateLabels(fields["labels"] ?? .null) : nil
        var liveBlock: LiveBlock?
        if hasBlock {
            guard case .string(let raw) = fields["live_block"], let block = LiveBlock(rawValue: raw) else {
                throw Invalid(what: "state.live_block")
            }
            liveBlock = block
        }
        guard case .int(let seq) = fields["seq"], seq >= 0 else { throw Invalid(what: "state.seq") }
        guard case .string(let rawPhase) = fields["phase"], let phase = Phase(rawValue: rawPhase) else {
            throw Invalid(what: "state.phase")
        }
        guard case .string(let rawMode) = fields["mode"], let mode = Mode(rawValue: rawMode) else {
            throw Invalid(what: "state.mode")
        }
        let agent = try object(fields["agent"] ?? .null, keys: ["id", "name"], "state.agent")
        guard case .string(let id) = agent["id"], id.hasPrefix("agt_"), id.count <= 68, id.count > 4 else {
            throw Invalid(what: "state.agent.id")
        }
        let name = try text(agent["name"], "state.agent.name")
        var app: AppInfo?
        if fields["app"] != .null {
            let fieldsApp = try object(fields["app"] ?? .null, keys: ["bundle_id", "name"], "state.app")
            let bundle = try text(fieldsApp["bundle_id"], "state.app.bundle_id")
            guard bundle.utf8.allSatisfy({ isBundleByte($0) }) else {
                throw Invalid(what: "state.app.bundle_id")
            }
            app = AppInfo(bundleID: bundle, name: try text(fieldsApp["name"], "state.app.name"))
        }
        return State(
            seq: seq, phase: phase, mode: mode, agentID: id, agentName: name, app: app, liveBlock: liveBlock,
            labels: labels)
    }

    /// F188 Rev 2 item 6: an object with exactly `sends` and `spends`, both bools; anything else is refused.
    static func stateLabels(_ value: JSONValue) throws(Invalid) -> Labels {
        let fields = try object(value, keys: ["sends", "spends"], "state.labels")
        guard case .bool(let sends) = fields["sends"], case .bool(let spends) = fields["spends"] else {
            throw Invalid(what: "state.labels")
        }
        return Labels(sends: sends, spends: spends)
    }

    static func object(_ value: JSONValue, keys: Set<String>, _ what: String) throws(Invalid) -> JSONObject {
        guard case .object(let object) = value, Set(object.members.map(\.key)) == keys,
            object.count == keys.count
        else { throw Invalid(what: "\(what): keys") }
        return object
    }

    static func text(_ value: JSONValue?, _ what: String) throws(Invalid) -> String {
        guard case .string(let string) = value, (1...255).contains(string.count) else {
            throw Invalid(what: what)
        }
        return string
    }

    static func isBundleByte(_ byte: UInt8) -> Bool {
        (0x30...0x39).contains(byte) || (0x41...0x5A).contains(byte) || (0x61...0x7A).contains(byte)
            || byte == 0x2E || byte == 0x2D
    }

    // --- encoding (app → brain) -------------------------------------------------------------------------

    public static let taskTextMax = 2000

    /// One canonical line, with its newline. A `task` must carry 1-2000 code points of text (the brain's limit,
    /// counted like Python's `len`) and a bundle id; anything else is refused here, never sent.
    public static func taskFields(_ message: AppMessage) -> (String, String, String)? {
        switch message {
        case .task(let id, let text, let app), .followUp(let id, let text, let app, _): (id, text, app)
        default: nil
        }
    }

    public static func encode(_ message: AppMessage) throws(Invalid) -> Data {
        if case .followUp(let id, _, _, let follows) = message, !isTaskID(follows) || follows == id {
            throw Invalid(what: "task.follows")
        }
        if let (id, text, app) = taskFields(message) {
            guard isTaskID(id) else { throw Invalid(what: "task.id") }
            guard (1...taskTextMax).contains(text.unicodeScalars.count) else {
                throw Invalid(what: "task.text")
            }
            guard (1...255).contains(app.utf8.count), app.utf8.allSatisfy({ isBundleByte($0) }) else {
                throw Invalid(what: "task.app")
            }
        }
        if case .listen(let id, let op, let app) = message { try checkListen(id: id, op: op, app: app) }
        try checkConfirm(message)
        let (type, body): (String, [(String, JSONValue)]) =
            switch message {
            case .task(let id, let text, let app):
                ("task", [("id", .string(id)), ("text", .string(text)), ("app", .string(app))])
            case .followUp(let id, let text, let app, let follows):
                (
                    "task",
                    [
                        ("id", .string(id)), ("text", .string(text)), ("app", .string(app)),
                        ("follows", .string(follows)),
                    ]
                )
            case .listen(let id, let op, let app):
                (
                    "listen",
                    [
                        ("id", .string(id)), ("op", .string(op.rawValue)),
                        ("app", app.map { .string($0) } ?? .null),
                    ]
                )
            case .confirmView(let card, let state):
                ("confirm_view", [("card", .string(card)), ("state", .string(state.rawValue))])
            case .confirmReply(let card, let actionID, let decisionID, let answer):
                (
                    "confirm_reply",
                    [
                        ("card", .string(card)), ("action_id", .string(actionID)),
                        ("decision_id", .string(decisionID)), ("answer", .string(answer.rawValue)),
                    ]
                )
            case .stop: ("stop", [])
            case .bye: ("bye", [])
            case .speaking(let on): ("speaking", [("on", .bool(on))])
            }
        let top: [(String, JSONValue)] = [
            ("v", .int(version)), ("type", .string(type)), ("body", .object(JSONObject(body)!)),
        ]
        // Only strings, ints and objects with fixed unique keys: CanonicalJSON can't fail here.
        var data = (try? CanonicalJSON.write(.object(JSONObject(top)!))) ?? Data()
        data.append(0x0A)
        return data
    }
}
