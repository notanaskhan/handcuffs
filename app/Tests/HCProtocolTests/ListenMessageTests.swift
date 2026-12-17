import Foundation
import Testing

@testable import HCProtocol

/// F102 (protocol v1.7, ADR 0043): `listen` (brain → client) and `listen_status` (client → brain) are
/// session-level, carry the app-minted utterance id, and use closed enums only (no text, no live field).
@Suite struct ListenMessageTests {
    static let utt = "utt_a1B2c3D4e5F6g7H8i9J0"

    static func fixture(_ name: String) -> Data {
        Repo.data(Repo.fixtures.appendingPathComponent("valid/\(name).json"))
    }

    @Test func listenFixtureDecodesToItsBody() throws {
        let message = try HCMessage.decode(line: Self.fixture("listen--start"))
        #expect(message.agent == HCMessage.sessionAgent)
        #expect(message.body == .listen(ListenBody(utteranceId: Self.utt, op: .start)))
    }

    @Test func listenStatusFactoryWritesTheFixturesBytes() throws {
        let message = HCMessage.listenStatus(
            id: "msg_0040listenstatus", tsNs: 402_077_651_757_540, utteranceId: Self.utt, state: .refused,
            reason: .privateModeInvalid)
        #expect(
            try message.encodeCanonical() == Self.fixture("listen_status--refused-private-mode-invalid"))
        let finished = HCMessage.listenStatus(
            id: "msg_0040listenstatus", tsNs: 402_077_651_757_540, utteranceId: Self.utt, state: .maxDuration,
            reason: nil)
        #expect(try finished.encodeCanonical() == Self.fixture("listen_status--max-duration"))
    }

    @Test func statesAndReasonsMatchTheSchema() {
        #expect(ListenState.allCases.count == 10)
        #expect(ListenRefusalReason.allCases.count == 11)
        #expect(ListenState.maxDuration.isTerminal == false)
        #expect(ListenState.finishing.isTerminal == false)
        #expect(ListenState.listening.isTerminal == false)
        for state in ListenState.allCases where ![.listening, .finishing, .maxDuration].contains(state) {
            #expect(state.isTerminal, "\(state)")
        }
    }

    @Test func listenIsBrainToClientAndStatusIsClientToBrain() {
        #expect(HCMessageType.brainToClient.contains(.listen))
        #expect(HCMessageType.clientToBrain.contains(.listenStatus))
    }
}
