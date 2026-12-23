import Foundation
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCAudio

/// Continuous listening (human 2026-12-22, ADR 0068 amendment): with no endpoint (`EndpointConfig.continuous`)
/// it keeps listening through pauses until a press (or Esc, or the 2-minute cap). Pauses still early-finalize, so
/// the text is already settled when the press finalizes the rest. The voice key itself is hands-free since
/// 2026-12-23 (HandsFreeEndpointTests); its 2-minute cap is unchanged.
extension HCAudioTests {
    static var continuous: ListenConfig {
        var config = ListenConfig.voiceKey
        config.endpointing = .continuous
        return config
    }

    @Test func theVoiceKeyConfigKeepsATwoMinuteCap() {
        let config = ListenConfig.voiceKey
        #expect(EndpointConfig.continuous.endpointAfter == nil)
        #expect(config.endpointing.finalizeAfter == .milliseconds(300))
        #expect(config.endpointing.validated() == config.endpointing)
        #expect(config.maxAudio == .seconds(120))
        #expect(config.backstop == .seconds(122))
        #expect(config.finalizeTimeout == .seconds(3))
    }

    @Test func pausesEarlyFinalizeButNeverEndTheUtterance() async throws {
        let rig = Rig()
        rig.config = Self.continuous
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add milk", startMs: 0, endMs: 500))
        rig.pause(50)  // five seconds of quiet after words
        await eventually { rig.finalizes.count == 1 }
        rig.speak(5)
        await rig.hear(.fake(" and eggs", startMs: 5500, endMs: 6000))
        rig.pause(100)
        await eventually { rig.finalizes.count == 2 }
        rig.controller.tick()
        await settle()
        #expect(rig.statuses.all == [.listening])
        #expect(rig.audio.isRunning && !rig.controller.isIdle)
        rig.controller.end()  // the second press: commit and finalize now
        await eventually { rig.finals.count == 1 }
        #expect(rig.statuses.all.prefix(2) == [.listening, .finishing])
        #expect(rig.finals.first?.text == "add milk and eggs")
        #expect(!rig.audio.isRunning)
        #expect(rig.lastSpan?.endpointed == false)
    }

    @Test func theCapSubmitsWhatWasHeardAtTwoMinutes() async throws {
        let rig = Rig()
        rig.config = .voiceKey
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("a long note", startMs: 0, endMs: 500))
        rig.chunks(119, level: Loud.speech, ms: 995)  // just under 2 minutes of audio
        rig.controller.tick()
        await settle()
        #expect(rig.statuses.all == [.listening])
        rig.chunks(2, level: Loud.speech, ms: 1000)
        await eventually { rig.finals.count == 1 }
        #expect(rig.statuses.all.prefix(2) == [.listening, .maxDuration])
        #expect(rig.finals.first?.text == "a long note")
    }
}
