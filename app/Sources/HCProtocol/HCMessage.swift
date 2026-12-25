import Foundation

/// One protocol v1 message. Decoding is strict parse → schema → typed model; encoding is typed →
/// JSONEncoder → strict parse → schema → canonical JSON, so nothing invalid is ever written.
public struct HCMessage: Sendable, Equatable {
    public static let sessionAgent = "agt_session"
    /// Default cap on one line, counting the trailing `\n`.
    public static let defaultMaxBytes = 4 * 1024 * 1024

    public var id: String
    public var agent: String
    public var tsNs: Int64
    public var body: HCBody

    public var type: HCMessageType { body.type }

    public init(id: String, agent: String, tsNs: Int64, body: HCBody) {
        self.id = id
        self.agent = agent
        self.tsNs = tsNs
        self.body = body
    }

    /// A fresh `msg_` id (32 hex characters).
    public static func makeID() -> String {
        "msg_" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }

    /// Decodes one line: exactly one JSON object, then at most one `\n`. No leading or trailing whitespace,
    /// no `\r`, no other raw newline. `maxBytes` counts the whole line and is checked before parsing.
    public static func decode(line: Data, maxBytes: Int = defaultMaxBytes) throws(HCProtocolError)
        -> HCMessage
    {
        guard line.count <= maxBytes else { throw HCProtocolError(stage: .parse, keyword: "too_large") }
        let json = line.last == 0x0A ? line.dropLast() : line[...]
        guard json.first == UInt8(ascii: "{"), json.last == UInt8(ascii: "}"), !json.contains(0x0A),
            !json.contains(0x0D)
        else {
            throw HCProtocolError(stage: .parse, keyword: "framing")
        }
        let value = try StrictJSON.parse(
            Data(json), maxDepth: StrictJSON.defaultMaxDepth, numbers: .diagnostic)
        let type = try HCSchema.sharedForValidation().validateMessage(value)
        return try HCMessageCoder.model(type, from: CanonicalJSON.write(value))
    }

    /// Canonical JSON plus `\n`, validated against the schema before it is returned.
    public func encodeCanonical() throws(HCProtocolError) -> Data {
        let value = try StrictJSON.parse(HCMessageCoder.encode(self))
        let checked = try HCSchema.sharedForValidation().validateMessage(value)
        guard checked == type else { throw HCProtocolError(stage: .model, pointer: "/type", keyword: "type") }
        var data = try CanonicalJSON.write(value)
        data.append(0x0A)
        return data
    }
}

extension HCMessage {
    /// Client → brain handshake (F021). Session-level, so the agent is `agt_session`.
    public static func hello(id: String = makeID(), tsNs: Int64, body: HelloBody) -> HCMessage {
        HCMessage(id: id, agent: sessionAgent, tsNs: tsNs, body: .hello(body))
    }

    /// Liveness ping (F021), sent by either side.
    public static func heartbeat(id: String = makeID(), tsNs: Int64, seq: Int64, tap: TapState?) -> HCMessage
    {
        HCMessage(
            id: id, agent: sessionAgent, tsNs: tsNs, body: .heartbeat(HeartbeatBody(seq: seq, tap: tap)))
    }

    /// Client → brain stop (F034): session-level, so the agent is `agt_session`.
    public static func stop(id: String = makeID(), tsNs: Int64, source: StopSource) -> HCMessage {
        HCMessage(id: id, agent: sessionAgent, tsNs: tsNs, body: .stop(StopBody(source: source)))
    }

    /// Client → brain answer to `arm` (F136): `refusal == nil` is `armed`. Session-level.
    public static func armResult(
        id: String = makeID(), tsNs: Int64, replyTo: String, refusal: ArmRefusalReason?
    )
        -> HCMessage
    {
        let body = ArmResultBody(
            replyTo: replyTo, status: refusal == nil ? .armed : .refused, reason: refusal)
        return HCMessage(id: id, agent: sessionAgent, tsNs: tsNs, body: .armResult(body))
    }

    /// Client → brain `act_result` with no timings, readback or AX error (F036: the refusals and the
    /// not-yet-supported answer). Agent-scoped: the act's own agent.
    public static func actResult(
        id: String = makeID(), tsNs: Int64, agent: String, actionId: String, status: ActStatus,
        reason: ActReason?, actUs: Int64? = nil, verifyUs: Int64? = nil, range: InsertedRange? = nil,
        via: ClickVia? = nil
    ) -> HCMessage {
        let body = ActResultBody(
            actionId: actionId, status: status, reason: reason, axError: nil, readback: nil, actUs: actUs,
            verifyUs: verifyUs, range: status == .verified ? range : nil, via: status == .refused ? nil : via)
        return HCMessage(id: id, agent: agent, tsNs: tsNs, body: .actResult(body))
    }

    /// Brain → client push-to-talk control (F102, v1.7): session-level.
    public static func listen(
        id: String = makeID(), tsNs: Int64, utteranceId: String, op: ListenOp, stream: Bool = false
    ) -> HCMessage {
        let body = ListenBody(utteranceId: utteranceId, op: op, stream: stream)
        return HCMessage(id: id, agent: sessionAgent, tsNs: tsNs, body: .listen(body))
    }

    /// Client → brain push-to-talk status (F102, v1.7): session-level; a reason iff refused.
    public static func listenStatus(
        id: String = makeID(), tsNs: Int64, utteranceId: String, state: ListenState,
        reason: ListenRefusalReason?, echo: ListenEcho? = nil
    ) -> HCMessage {
        let body = ListenStatusBody(utteranceId: utteranceId, state: state, reason: reason, echo: echo)
        return HCMessage(id: id, agent: sessionAgent, tsNs: tsNs, body: .listenStatus(body))
    }

    /// Client → brain `task_cancelled` (F185, v1.9): agent-scoped, the cancelled task's own agent.
    public static func taskCancelled(
        id: String = makeID(), tsNs: Int64, agent: String, body: TaskCancelledBody
    ) -> HCMessage {
        HCMessage(id: id, agent: agent, tsNs: tsNs, body: .taskCancelled(body))
    }

    /// Client → brain `apps_result` (F191, v1.12): agent-scoped, the request's own agent.
    public static func appsResult(id: String = makeID(), tsNs: Int64, agent: String, body: AppsResultBody)
        -> HCMessage
    {
        HCMessage(id: id, agent: agent, tsNs: tsNs, body: .appsResult(body))
    }

    /// Client → brain transcript (F093): session-level, so the agent is `agt_session`.
    public static func transcript(id: String = makeID(), tsNs: Int64, body: TranscriptBody) -> HCMessage {
        HCMessage(id: id, agent: sessionAgent, tsNs: tsNs, body: .transcript(body))
    }

    /// Client → brain audio for cloud speech (ADR 0088, v1.23): session-level, like `transcript`.
    public static func audio(id: String = makeID(), tsNs: Int64, body: HCBody) -> HCMessage {
        HCMessage(id: id, agent: sessionAgent, tsNs: tsNs, body: body)
    }
}
