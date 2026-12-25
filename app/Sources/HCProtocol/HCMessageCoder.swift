import Foundation

/// Bridges validated canonical bytes and the typed models through Foundation's coders. Only ever fed
/// bytes that passed StrictJSON and the schema, so JSONDecoder's leniency can't be reached.
enum HCMessageCoder {
    struct Wire<Body> {
        let v: Int
        let id: String
        let type: HCMessageType
        let agent: String
        let tsNs: Int64
        let body: Body
    }

    static func model(_ type: HCMessageType, from data: Data) throws(HCProtocolError) -> HCMessage {
        switch type {
        case .hello: try decode(data, HelloBody.self, HCBody.hello)
        case .helloOk: try decode(data, HelloOkBody.self, HCBody.helloOk)
        case .helloErr: try decode(data, HelloErrBody.self, HCBody.helloErr)
        case .observe: try decode(data, ObserveBody.self, HCBody.observe)
        case .observation: try decode(data, ObservationBody.self, HCBody.observation)
        case .act: try decode(data, ActBody.self, HCBody.act)
        case .actResult: try decode(data, ActResultBody.self, HCBody.actResult)
        case .bringForward: try decode(data, BringForwardBody.self, HCBody.bringForward)
        case .bringForwardDone: try decode(data, BringForwardDoneBody.self, HCBody.bringForwardDone)
        case .bringBack: try decode(data, BringBackBody.self, HCBody.bringBack)
        case .bringBackDone: try decode(data, BringBackDoneBody.self, HCBody.bringBackDone)
        case .arm: try decode(data, ArmBody.self, HCBody.arm)
        case .disarm: try decode(data, DisarmBody.self, HCBody.disarm)
        case .armResult: try decode(data, ArmResultBody.self, HCBody.armResult)
        case .stop: try decode(data, StopBody.self, HCBody.stop)
        case .stopped: try decode(data, StoppedBody.self, HCBody.stopped)
        case .focusChanged: try decode(data, FocusChangedBody.self, HCBody.focusChanged)
        case .userActivity: try decode(data, UserActivityBody.self, HCBody.userActivity)
        case .overlay: try decode(data, OverlayBody.self, HCBody.overlay)
        case .confirmShow: try decode(data, ConfirmShowBody.self, HCBody.confirmShow)
        case .confirmReply: try decode(data, ConfirmReplyBody.self, HCBody.confirmReply)
        case .listen: try decode(data, ListenBody.self, HCBody.listen)
        case .listenStatus: try decode(data, ListenStatusBody.self, HCBody.listenStatus)
        case .transcript: try decode(data, TranscriptBody.self, HCBody.transcript)
        case .audioBegin: try decode(data, AudioBeginBody.self, HCBody.audioBegin)
        case .audioFrame: try decode(data, AudioFrameBody.self, HCBody.audioFrame)
        case .audioEnd: try decode(data, AudioEndBody.self, HCBody.audioEnd)
        case .heartbeat: try decode(data, HeartbeatBody.self, HCBody.heartbeat)
        case .taskCancel: try decode(data, TaskCancelBody.self, HCBody.taskCancel)
        case .taskCancelled: try decode(data, TaskCancelledBody.self, HCBody.taskCancelled)
        case .apps: try decode(data, AppsBody.self, HCBody.apps)
        case .appsResult: try decode(data, AppsResultBody.self, HCBody.appsResult)
        case .screen: try decode(data, ScreenBody.self, HCBody.screen)
        case .screenResult: try decode(data, ScreenResultBody.self, HCBody.screenResult)
        case .hitTest: try decode(data, HitTestBody.self, HCBody.hitTest)
        case .hitResult: try decode(data, HitResultBody.self, HCBody.hitResult)
        case .input: try decode(data, InputBody.self, HCBody.input)
        case .inputResult: try decode(data, InputResultBody.self, HCBody.inputResult)
        case .map: try decode(data, MapBody.self, HCBody.map)
        case .mapResult: try decode(data, MapResultBody.self, HCBody.mapResult)
        }
    }

    private static func decode<Body: Codable>(_ data: Data, _: Body.Type, _ wrap: (Body) -> HCBody)
        throws(HCProtocolError) -> HCMessage
    {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        do {
            let wire = try decoder.decode(Wire<Body>.self, from: data)
            return HCMessage(id: wire.id, agent: wire.agent, tsNs: wire.tsNs, body: wrap(wire.body))
        } catch let error as DecodingError {
            throw HCProtocolError(stage: .model, pointer: pointer(of: error), keyword: "decode")
        } catch {
            throw HCProtocolError(stage: .model, keyword: "decode")
        }
    }

    /// Only the coding path (schema-checked key names and indices); DecodingError's debug text may quote
    /// values and is dropped.
    private static func pointer(of error: DecodingError) -> String {
        let context: DecodingError.Context? =
            switch error {
            case .typeMismatch(_, let c), .valueNotFound(_, let c), .keyNotFound(_, let c),
                .dataCorrupted(let c):
                c
            @unknown default: nil
            }
        let path: [PathComponent] = (context?.codingPath ?? []).map {
            $0.intValue.map(PathComponent.index) ?? .key($0.stringValue)
        }
        return jsonPointer(path)
    }

    static func encode(_ message: HCMessage) throws(HCProtocolError) -> Data {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let wire = Wire(
            v: ProtocolVersion.major, id: message.id, type: message.type, agent: message.agent,
            tsNs: message.tsNs, body: message.body)
        do {
            return try encoder.encode(wire)
        } catch {
            throw HCProtocolError(stage: .model, keyword: "encode")
        }
    }
}

extension HCMessageCoder.Wire: Decodable where Body: Decodable {}
extension HCMessageCoder.Wire: Encodable where Body: Encodable {}

/// Encodes as the inner body; decoding picks the body type from the message type instead.
extension HCBody: Encodable {
    public func encode(to encoder: any Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .hello(let body): try container.encode(body)
        case .helloOk(let body): try container.encode(body)
        case .helloErr(let body): try container.encode(body)
        case .observe(let body): try container.encode(body)
        case .observation(let body): try container.encode(body)
        case .act(let body): try container.encode(body)
        case .actResult(let body): try container.encode(body)
        case .bringForward(let body): try container.encode(body)
        case .bringForwardDone(let body): try container.encode(body)
        case .bringBack(let body): try container.encode(body)
        case .bringBackDone(let body): try container.encode(body)
        case .arm(let body): try container.encode(body)
        case .disarm(let body): try container.encode(body)
        case .armResult(let body): try container.encode(body)
        case .stop(let body): try container.encode(body)
        case .stopped(let body): try container.encode(body)
        case .focusChanged(let body): try container.encode(body)
        case .userActivity(let body): try container.encode(body)
        case .overlay(let body): try container.encode(body)
        case .confirmShow(let body): try container.encode(body)
        case .confirmReply(let body): try container.encode(body)
        case .listen(let body): try container.encode(body)
        case .listenStatus(let body): try container.encode(body)
        case .transcript(let body): try container.encode(body)
        case .audioBegin(let body): try container.encode(body)
        case .audioFrame(let body): try container.encode(body)
        case .audioEnd(let body): try container.encode(body)
        case .heartbeat(let body): try container.encode(body)
        case .taskCancel(let body): try container.encode(body)
        case .taskCancelled(let body): try container.encode(body)
        case .apps(let body): try container.encode(body)
        case .appsResult(let body): try container.encode(body)
        case .screen(let body): try container.encode(body)
        case .screenResult(let body): try container.encode(body)
        case .hitTest(let body): try container.encode(body)
        case .hitResult(let body): try container.encode(body)
        case .input(let body): try container.encode(body)
        case .inputResult(let body): try container.encode(body)
        case .map(let body): try container.encode(body)
        case .mapResult(let body): try container.encode(body)
        }
    }
}
