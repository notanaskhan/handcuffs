import Foundation
import Testing

@testable import HCAppCore

/// F102 (app channel v1.2, ADR 0043): `listen` encodes to the fixture bytes the brain decodes; `mic` and `heard`
/// decode strictly from the fixtures the brain's encoder writes (tests/unit/app/test_voice_messages.py).
@Suite struct AppChannelVoiceTests {
    static let utt = "utt_K3m9Q2x7Z1b5N8c4V6d0"

    static func decode(_ name: String) throws -> AppChannelCodec.BrainMessage {
        try AppChannelCodec.decode(Data(try ModelTests.fixture(name).dropLast()))
    }

    @Test func listenEncodesToTheFixtureBytes() throws {
        #expect(
            try AppChannelCodec.encode(.listen(id: Self.utt, op: .start, app: "com.apple.Notes"))
                == (try ModelTests.fixture("valid/listen_start.json")))
        #expect(
            try AppChannelCodec.encode(.listen(id: Self.utt, op: .end, app: nil))
                == (try ModelTests.fixture("valid/listen_end.json")))
        #expect(
            try AppChannelCodec.encode(.listen(id: Self.utt, op: .cancel, app: nil))
                == (try ModelTests.fixture("valid/listen_cancel.json")))
    }

    @Test func theListenEncoderRefusesWhatTheBrainWouldRefuse() {
        let bad: [AppChannelCodec.AppMessage] = [
            .listen(id: "utt_short", op: .start, app: "com.apple.Notes"),
            .listen(id: Self.utt, op: .start, app: nil),
            .listen(id: Self.utt, op: .end, app: "com.apple.Notes"),
            .listen(id: Self.utt, op: .start, app: "com.apple Notes"),
            .listen(id: Self.utt + "\n", op: .end, app: nil),
        ]
        for message in bad {
            #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.encode(message) }
        }
    }

    @Test func micFixturesDecode() throws {
        let names = try FileManager.default.contentsOfDirectory(
            atPath: ModelTests.fixtures.appendingPathComponent("valid").path
        ).filter { $0.hasPrefix("mic_") }
        #expect(names.count >= 15)
        for name in names {
            guard case .mic(let mic) = try Self.decode("valid/\(name)") else {
                Issue.record("\(name)")
                continue
            }
            #expect(mic.id == Self.utt)
            #expect((mic.state == .refused) == (mic.reason != nil), "\(name)")
        }
        guard case .mic(let busy) = try Self.decode("valid/mic_refused_busy.json"),
            case .mic(let cap) = try Self.decode("valid/mic_max_duration.json")
        else {
            Issue.record()
            return
        }
        #expect(busy.state == .refused && busy.reason == .busy)
        #expect(cap.state == .maxDuration && !cap.state.isTerminal)
    }

    /// ADR 0083 (app channel 1.14): the mic's echo mode, on `listening` only.
    @Test func micEchoDecodesOnListeningOnly() throws {
        guard case .mic(let on) = try Self.decode("valid/mic_listening_echo_cancelled.json"),
            case .mic(let raw) = try Self.decode("valid/mic_listening_echo_raw.json"),
            case .mic(let plain) = try Self.decode("valid/mic_listening.json")
        else {
            Issue.record()
            return
        }
        #expect(on.echo == .cancelled && raw.echo == .raw && plain.echo == nil)
        let line = { (body: String) in Data(#"{"body":\#(body),"type":"mic","v":1}"#.utf8) }
        for bad in [
            #"{"echo":"on","id":"\#(Self.utt)","reason":null,"state":"listening"}"#,
            #"{"echo":"raw","id":"\#(Self.utt)","reason":null,"state":"finished"}"#,
            #"{"echo":1,"id":"\#(Self.utt)","reason":null,"state":"listening"}"#,
        ] {
            #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(line(bad)) }
        }
    }

    @Test func terminalStates() {
        let open: Set<AppChannelCodec.MicState> = [.listening, .finishing, .maxDuration]
        for state in AppChannelCodec.MicState.allCases {
            #expect(state.isTerminal == !open.contains(state), "\(state)")
        }
        #expect(AppChannelCodec.MicState.allCases.count == 10)
        #expect(AppChannelCodec.MicReason.allCases.count == 14)
    }

    @Test func heardFixturesDecode() throws {
        guard case .heard(let partial) = try Self.decode("valid/heard_partial.json"),
            case .heard(let final) = try Self.decode("valid/heard_final.json"),
            case .heard(let empty) = try Self.decode("valid/heard_final_empty.json")
        else {
            Issue.record()
            return
        }
        #expect(partial == AppChannelCodec.Heard(id: Self.utt, final: false, text: "click incre"))
        #expect(final == AppChannelCodec.Heard(id: Self.utt, final: true, text: "click Increment"))
        #expect(empty.final && empty.text.isEmpty)
    }

    @Test func badVoiceLinesAreRefused() {
        for line in [
            #"{"v":1,"type":"mic","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","state":"listening","reason":"busy"}}"#,
            #"{"v":1,"type":"mic","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","state":"refused","reason":null}}"#,
            #"{"v":1,"type":"mic","body":{"id":"utt_x","state":"listening","reason":null}}"#,
            #"{"v":1,"type":"heard","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","final":"yes","text":"a"}}"#,
            #"{"v":1,"type":"heard","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","final":true,"text":"a","live":true}}"#,
            #"{"v":1,"type":"listen","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","op":"end","app":null}}"#,
        ] {
            #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(Data(line.utf8)) }
        }
        let long = String(repeating: "x", count: 4001)
        let line =
            #"{"v":1,"type":"heard","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","final":true,"text":""#
            + long + #""}}"#
        #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(Data(line.utf8)) }
    }
}
