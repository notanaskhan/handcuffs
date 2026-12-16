import Foundation
import Testing

@testable import HCProtocol

@Suite struct MessageTests {
    static let heartbeat = Repo.data(Repo.fixtures.appendingPathComponent("valid/heartbeat--client.json"))

    @Test func maxBytesCountsTheWholeLineIncludingTheNewline() throws {
        let size = Self.heartbeat.count
        #expect(Self.heartbeat.last == 0x0A)
        _ = try HCMessage.decode(line: Self.heartbeat, maxBytes: size)
        #expect(throws: HCProtocolError(stage: .parse, keyword: "too_large")) {
            try HCMessage.decode(line: Self.heartbeat, maxBytes: size - 1)
        }
        #expect(throws: HCProtocolError(stage: .parse, keyword: "too_large")) {
            try HCMessage.decode(line: Self.heartbeat.dropLast(), maxBytes: size - 2)
        }
        #expect(HCMessage.defaultMaxBytes == 4 * 1024 * 1024)
    }

    @Test func acceptsOneObjectWithOrWithoutTheTrailingNewline() throws {
        let withNewline = try HCMessage.decode(line: Self.heartbeat)
        #expect(try HCMessage.decode(line: Self.heartbeat.dropLast()) == withNewline)
    }

    @Test(arguments: [
        "\r\n", "\n\n", " \n", "\r",
    ])
    func rejectsOtherLineEndings(_ ending: String) {
        let line = Self.heartbeat.dropLast() + Data(json: ending)
        #expect(throws: HCProtocolError.self) { try HCMessage.decode(line: Data(line)) }
    }

    @Test func rejectsLeadingWhitespaceAndInteriorNewlines() {
        #expect(throws: HCProtocolError(stage: .parse, keyword: "framing")) {
            try HCMessage.decode(line: Data(json: " ") + Self.heartbeat)
        }
        let split = Data(json: "{\"agent\":\n\"agt_session\"}\n")
        #expect(throws: HCProtocolError(stage: .parse, keyword: "framing")) {
            try HCMessage.decode(line: split)
        }
        #expect(throws: HCProtocolError.self) { try HCMessage.decode(line: Data()) }
        #expect(throws: HCProtocolError.self) { try HCMessage.decode(line: Data(json: "[]\n")) }
    }

    @Test func rawCarriageReturnInsideTheLineIsAFramingError() {
        let text = String(decoding: Self.heartbeat, as: UTF8.self)
            .replacingOccurrences(of: "\"agent\":", with: "\"agent\":\r")
        #expect(text.contains("\r"))
        #expect(throws: HCProtocolError(stage: .parse, keyword: "framing")) {
            try HCMessage.decode(line: Data(json: text))
        }
    }

    @Test func int64MaxRoundTripsInTsNsAndSeq() throws {
        let message = HCMessage.heartbeat(id: "msg_maxvalue1", tsNs: .max, seq: .max, tap: nil)
        let line = try message.encodeCanonical()
        let text =
            #"{"agent":"agt_session","body":{"seq":9223372036854775807,"tap":null},"#
            + #""id":"msg_maxvalue1","ts_ns":9223372036854775807,"type":"heartbeat","v":1}"# + "\n"
        #expect(String(decoding: line, as: UTF8.self) == text)
        #expect(try HCMessage.decode(line: line) == message)
    }

    @Test func helloConstructorEncodesASessionHello() throws {
        let body = HelloBody(
            token: String(repeating: "ab", count: 32), clientVersion: "0.1.0", minor: 0,
            types: HCMessageType.allCases,
            permissions: Permissions(
                accessibility: .granted, screenRecording: .denied, inputMonitoring: .notDetermined,
                microphone: .granted),
            capabilities: [.ax, .stopTap, .onDeviceStt])
        let message = HCMessage.hello(tsNs: 42, body: body)
        #expect(message.agent == "agt_session")
        #expect(message.id.hasPrefix("msg_"))
        let line = try message.encodeCanonical()
        #expect(try HCMessage.decode(line: line) == message)
        let text = String(decoding: line, as: UTF8.self)
        #expect(
            text.contains(#""screen_recording":"denied""#)
                && text.contains(#""input_monitoring":"not_determined""#))
        #expect(text.contains(#""capabilities":["ax","stop_tap","on_device_stt"]"#))
    }

    @Test func encoderRefusesAnInvalidMessage() {
        let bad = HCMessage.heartbeat(id: "nope", tsNs: 1, seq: 1, tap: .ok)
        #expect(throws: HCProtocolError(stage: .schema, pointer: "/id", keyword: "pattern")) {
            try bad.encodeCanonical()
        }
        let negative = HCMessage.heartbeat(id: "msg_negative1", tsNs: -1, seq: 1, tap: .ok)
        #expect(throws: HCProtocolError(stage: .schema, pointer: "/ts_ns", keyword: "minimum")) {
            try negative.encodeCanonical()
        }
        let agent = HCMessage(id: "msg_wrongagent", agent: "agt_main", tsNs: 1, body: .arm(ArmBody()))
        #expect(throws: HCProtocolError(stage: .schema, pointer: "/agent", keyword: "const")) {
            try agent.encodeCanonical()
        }
    }

    @Test(arguments: [
        ("hello", ["body", "token"]), ("hello_ok", ["body", "ticket_key"]),
    ])
    func errorsNeverCarryValues(_ fixture: String, _ path: [String]) throws {
        let sentinel = "SENTINEL-c0ffee-secret"
        let hexSentinel = "5e5e5e5e" + String(repeating: "c0ffee00", count: 7)
        let badValue = try fixtureLine(fixture, setting: path, to: .string(sentinel))
        var lines = [badValue]
        // Valid secret, but the message fails elsewhere (unknown body key, wrong agent, bad JSON).
        let validSecret = try fixtureLine(fixture, setting: path, to: .string(hexSentinel))
        let parsed = try StrictJSON.parse(validSecret)
        lines.append(try CanonicalJSON.write(replacing(parsed, ["agent"], with: .string("agt_\(sentinel)"))))
        lines.append(
            try CanonicalJSON.write(replacing(parsed, ["body", "minor"], with: .string(hexSentinel))))
        lines.append(validSecret.dropLast(1) + Data(json: ",\"\(hexSentinel)\":1}"))
        lines.append(Data(json: "{\"token\":\"\(hexSentinel)\",\"token\":\"\(hexSentinel)\"}"))
        lines.append(Data(json: "{\"token\":\"\(hexSentinel)\u{1}\"}"))
        for line in lines {
            let error = schemaError { _ = try HCMessage.decode(line: line) }
            #expect(error != nil)
            for text in [
                String(describing: error), error?.localizedDescription ?? "", "\(error.debugDescription)",
            ] {
                #expect(!text.contains(sentinel) && !text.contains(hexSentinel) && !text.contains("c0ffee"))
            }
        }
    }

    @Test func observationWith400ElementsTiming() throws {
        let url = Repo.fixtures.appendingPathComponent("valid/observation.json")
        guard case .object(let root) = try StrictJSON.parse(Repo.data(url)),
            case .object(let body)? = root["body"],
            case .array(let elements)? = body["elements"], case .object(let element) = elements[0]
        else { return #expect(Bool(false)) }
        let many: [JSONValue] = (1...400).map { index in
            let pairs = element.members.map { member -> (String, JSONValue) in
                switch member.key {
                case "ref": ("ref", .string("e\(index)"))
                case "label": ("label", .string("Row \(index) — label with ünïcode 🙂"))
                default: (member.key, member.value)
                }
            }
            return .object(JSONObject(pairs)!)
        }
        let line =
            try CanonicalJSON.write(replacing(.object(root), ["body", "elements"], with: .array(many)))
            + Data(json: "\n")
        let clock = ContinuousClock()
        let rounds = 20
        var message: HCMessage?
        let decode = try clock.measure { for _ in 0..<rounds { message = try HCMessage.decode(line: line) } }
        var encoded = Data()
        let encode = try clock.measure { for _ in 0..<rounds { encoded = try message!.encodeCanonical() } }
        #expect(encoded == line)
        print(
            "observation 400 rows, \(line.count) bytes: decode \(decode / rounds), encode \(encode / rounds)")
        #expect(decode / rounds < .seconds(1) && encode / rounds < .seconds(1))
    }
}
