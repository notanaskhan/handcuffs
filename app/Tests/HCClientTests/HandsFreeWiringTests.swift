import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// Hands-free (ADR 0068 amendment 2026-12-23): the app starts one utterance per spoken command. Back to back, each
/// gets its own recognizer session, the mic stops between them, and nothing the wiring keeps grows with the count.
extension VoiceWiringTests {
    static func id(_ n: Int) -> String { "utt_handsfree_\(n)" }

    @Test func manyUtterancesBackToBackLeaveNothingBehind() async {
        let rig = Rig { _, speech in
            speech.finishResults = [.fake("open notes", startMs: 0, endMs: 500, finalizedThroughMs: 500)]
        }
        let rounds = 12
        for n in 1...rounds {
            rig.listen(.start, Self.id(n))
            await Self.until("listening \(n)") { rig.audio.isRunning }
            rig.listen(.end, Self.id(n))
            await Self.until("finished \(n)") {
                rig.sent.statuses.contains { $0.0 == Self.id(n) && $0.1 == .finished }
            }
            #expect(!rig.audio.isRunning)
        }
        await Self.until("begins done") { rig.wiring.beginsRunning == 0 }
        #expect(rig.speech.sessions.count == rounds)
        #expect(rig.sent.transcripts.filter(\.isFinal).count == rounds)
        #expect(rig.wiring.controller.isIdle)
    }

    @Test func theLiveConfigIsHandsFree() {
        let config = VoiceWiring<ContinuousClock>.liveConfig
        #expect(config.endpointing.endpointAfter == EndpointConfig.handsFreeEndpoint)
        #expect(config.endpointing.unfinishedEndpointAfter == EndpointConfig.handsFreeUnfinishedEndpoint)
        #expect(config.maxAudio == .seconds(120))
    }
}
