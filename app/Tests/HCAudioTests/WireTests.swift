import Foundation
import HCAudio
import HCProtocol
import Testing

/// What goes on the wire: the existing v1 `transcript`, byte for byte against the golden fixtures.
extension HCAudioTests {
    private static func fixture(_ name: String) throws -> Data {
        try Data(contentsOf: AudioPaths.fixtures.appendingPathComponent("\(name).json"))
    }

    @Test func aPartialMatchesItsGoldenFixture() throws {
        let message = HCMessage.transcript(
            id: "msg_0009transcriptpartial", tsNs: 402_077_651_757_509,
            body: TranscriptBody(
                utteranceId: "utt_1", isFinal: false, text: "add milk", confidencePct: nil,
                audioEndUs: 900_000))
        #expect(try message.encodeCanonical() == (try Self.fixture("transcript--partial")))
        #expect(message.agent == "agt_session")
    }

    @Test func anEmptyFinalMatchesItsGoldenFixture() throws {
        let message = HCMessage.transcript(
            id: "msg_0009transcriptempty", tsNs: 402_077_651_757_509,
            body: TranscriptBody(
                utteranceId: "utt_2", isFinal: true, text: "", confidencePct: nil, audioEndUs: 0))
        #expect(try message.encodeCanonical() == (try Self.fixture("transcript--empty-final")))
    }

    @Test func theExistingFinalFixtureRoundTrips() throws {
        let data = try Self.fixture("transcript")
        let message = try HCMessage.decode(line: data)
        let rebuilt = HCMessage.transcript(
            id: message.id, tsNs: message.tsNs,
            body: TranscriptBody(
                utteranceId: "utt_1", isFinal: true, text: "add milk to my shopping note", confidencePct: 92,
                audioEndUs: 1_830_000))
        #expect(try rebuilt.encodeCanonical() == data)
    }

    @Test func utteranceIDsMatchTheSchemaPattern() throws {
        let ids = UtteranceIDs(random: { UInt64.max })
        let first = ids.next()
        #expect(first == "utt_ffffffffffff_1")
        #expect(ids.next() == "utt_ffffffffffff_2")
        let message = HCMessage.transcript(
            tsNs: 1,
            body: TranscriptBody(
                utteranceId: first, isFinal: true, text: "x", confidencePct: 0, audioEndUs: 1))
        _ = try message.encodeCanonical()
    }

    @Test func aCappedTextIsStillValidOnTheWire() throws {
        let text = TranscriptText.cap(String(repeating: "ab👨‍👩‍👧‍👦", count: 1000))
        let message = HCMessage.transcript(
            tsNs: 1,
            body: TranscriptBody(
                utteranceId: "utt_1", isFinal: true, text: text, confidencePct: nil, audioEndUs: 1))
        _ = try message.encodeCanonical()
    }
}
