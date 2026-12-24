import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// ADR 0083: the client says on `listening` whether its mic cancels the Mac's own sound, and says it again
/// when voice processing falls back to the raw mic mid-utterance. Fakes only.
@Suite struct VoiceEchoTests {
    typealias Rig = VoiceWiringTests.Rig

    static func echoes(_ rig: Rig) -> [(ListenState, ListenEcho?)] {
        rig.sent.all.compactMap {
            if case .listenStatus(let b) = $0.body { return (b.state, b.echo) }
            return nil
        }
    }

    @Test func listeningSaysTheEchoModeAndOtherStatesSayNothing() async {
        let rig = Rig { audio, speech in
            audio.echo = .cancelled
            speech.finishResults = [.fake("open notes", startMs: 0, endMs: 600, finalizedThroughMs: 600)]
        }
        rig.listen(.start)
        await VoiceWiringTests.until("listening") { rig.sent.statuses.contains { $0.1 == .listening } }
        rig.listen(.end)
        await VoiceWiringTests.until("finished") { rig.sent.statuses.contains { $0.1 == .finished } }
        let seen = Self.echoes(rig)
        #expect(seen.first.map { $0.0 == .listening && $0.1 == .cancelled } == true)
        #expect(seen.dropFirst().allSatisfy { $0.1 == nil })
    }

    @Test func aBackendThatDoesNotSayIsTheRawMic() async {
        let rig = Rig()  // the fake's echo is nil
        rig.listen(.start)
        await VoiceWiringTests.until("listening") { rig.sent.statuses.contains { $0.1 == .listening } }
        #expect(Self.echoes(rig).first.map { $0.1 == .raw } == true)
    }

    @Test func aMidUtteranceFallbackIsReportedAsListeningRaw() async {
        let rig = Rig { audio, _ in audio.echo = .cancelled }
        rig.listen(.start)
        await VoiceWiringTests.until("listening") { rig.sent.statuses.contains { $0.1 == .listening } }
        rig.audio.fallBackToRaw()
        let seen = Self.echoes(rig)
        #expect(seen.count == 2 && seen.last.map { $0.0 == .listening && $0.1 == .raw } == true)
        #expect(rig.sent.statuses.allSatisfy { $0.0 == VoiceWiringTests.utt })
    }

    @Test func aFallbackWithNoUtteranceListeningSendsNothing() async {
        let rig = Rig { audio, _ in audio.echo = .cancelled }
        rig.listen(.start)
        await VoiceWiringTests.until("listening") { rig.sent.statuses.contains { $0.1 == .listening } }
        rig.listen(.cancel)
        await VoiceWiringTests.until("cancelled") { rig.sent.statuses.contains { $0.1 == .cancelled } }
        let before = rig.sent.all.count
        rig.audio.fallBackToRaw()
        #expect(rig.sent.all.count == before)
    }
}
