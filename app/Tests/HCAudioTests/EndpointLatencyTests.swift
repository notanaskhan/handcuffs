import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// F094 test step 2 ("stt_tail span recorded"): E1–E6 on the manual clock, and Rev 2 item 2 (a finalize
/// never gates the final).
extension HCAudioTests {
    /// E1: the early finalize is asked for at the instant of the chunk that reaches 300 ms of silence.
    @Test func theEarlyFinalizeAddsNoClockTime() async throws {
        let rig = Rig()
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add", startMs: 0, endMs: 500))
        rig.pause(3)
        await eventually { rig.finalizes.count == 1 }
        let call = try #require(rig.finalizes.first)
        #expect(call.at == .milliseconds(800))
        #expect(call.throughUs == 800_000)
        #expect(call.throughUs <= call.fedUs)
        #expect(rig.sent.all.count == 1)  // the partial; a finalize sends nothing
    }

    /// E2 + E3: the endpoint stops the mic and finishes at the crossing chunk's instant; stt_tail is
    /// the endpoint silence plus the recognizer's finish time, exactly.
    @Test func sttTailIsTheSilenceUntilTheEndpointPlusTheFinish() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(120)
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add", startMs: 0, endMs: 500))
        rig.pause(5)
        await eventually { rig.log.calls.contains("finish") }
        #expect(rig.clock.now.offset == .milliseconds(1000))
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(120))
        await eventually { rig.spans.all.count == 1 }
        let span = try #require(rig.lastSpan)
        #expect(span.sttTailUs == 620_000)
        #expect(span.tailUs == 120_000)
        #expect(span.speechEndUs == 500_000)
    }

    /// E4: a release inside the pause, after the early finalize.
    @Test func aReleaseInsideThePauseIsMeasuredFromTheSpeechEnd() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(40)
        rig.speech.finalizeTakes = .milliseconds(50)
        await rig.listen()
        rig.speak(9)
        await rig.hear(.fake("add milk", startMs: 0, endMs: 900))
        rig.speak(1)
        rig.pause(3)
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(50))
        await eventually { rig.clock.sleeping == 0 }
        rig.controller.end()
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(40))
        await eventually { rig.finals.count == 1 }
        let span = try #require(rig.lastSpan)
        #expect(span.tailUs == 40_000)
        #expect(span.sttTailUs == 390_000)
        #expect(span.earlyFinalizations == 1)
        #expect(!span.endpointed)
    }

    /// E5: no speech, or levels we never knew → no stt_tail.
    @Test func noKnownSpeechEndMeansNoSttTail() async throws {
        let quiet = Rig()
        await quiet.listen()
        quiet.pause(10)
        quiet.controller.end()
        await eventually { quiet.finals.count == 1 }
        #expect(quiet.finals.first?.text == "")
        let silent = try #require(quiet.lastSpan)
        #expect(silent.speechEndUs == nil)
        #expect(silent.sttTailUs == nil)
        #expect(quiet.finalizes.isEmpty)

        let unknown = Rig()
        await unknown.listen()
        for _ in 0..<10 {
            unknown.clock.advance(by: .milliseconds(100))
            unknown.audio.deliver(ms: 100)
        }
        unknown.controller.end()
        await eventually { unknown.finals.count == 1 }
        let span = try #require(unknown.lastSpan)
        #expect(span.speechEndUs == 1_000_000)
        #expect(span.sttTailUs == nil)
        #expect(span.speechUs == 1_000_000)
        #expect(unknown.finalizes.isEmpty)
    }

    /// E6: no final, no stt_tail.
    @Test func everyWayOutWithoutAFinalHasNoSttTail() async throws {
        for exit in 0..<3 {
            let rig = Rig()
            await rig.listen()
            rig.speak(5)
            await rig.hear(.fake("add", startMs: 0, endMs: 500))
            switch exit {
            case 0: rig.controller.cancel()
            case 1: rig.controller.stopNow()
            default: rig.audio.interrupt(.configurationChanged)
            }
            await eventually { rig.spans.all.count == 1 }
            let span = try #require(rig.lastSpan)
            #expect(span.sttTailUs == nil, "\(exit)")
            #expect(span.speechEndUs == 500_000, "\(exit)")
            #expect(rig.finals.isEmpty, "\(exit)")
        }
    }

    // MARK: - Rev 2 item 2: a finalize that never completes gates nothing

    /// Puts a rig in a pause whose finalize never returns until the test resolves it.
    private static func hungPause(endpoint: Bool = true) async -> Rig {
        let rig = Rig()
        rig.speech.finalizeHangs = true
        if !endpoint { rig.config.endpointing.endpointAfter = nil }
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add", startMs: 0, endMs: 500))
        rig.pause(3)
        await eventually { rig.session?.pendingFinalizes == 1 }
        return rig
    }

    @Test func aHungFinalizeDoesNotHoldBackTheReleaseFinal() async {
        let rig = await Self.hungPause()
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        rig.session?.resolveFinalizes(throwing: .failed(code: 7))
        await settle()
        #expect(rig.finals.count == 1)
        #expect(rig.sent.all.count == 2)
        #expect(rig.statuses.all == [.listening, .finishing, .finished])
    }

    @Test func aHungFinalizeDoesNotHoldBackTheEndpointFinal() async {
        let rig = await Self.hungPause()
        rig.pause(2)
        await eventually { rig.finals.count == 1 }
        rig.session?.resolveFinalizes(throwing: nil)
        await settle()
        #expect(rig.finals.count == 1)
        #expect(rig.statuses.all == [.listening, .endpointed, .finished])
    }

    @Test func aHungFinalizeThenAStopOrCancelSendsNothing() async {
        for exit in 0..<3 {
            let rig = await Self.hungPause()
            let sent = rig.sent.all.count
            switch exit {
            case 0: rig.controller.cancel()
            case 1: rig.controller.stopNow()
            default:
                rig.latch.set()
                rig.controller.tick()
            }
            await settle()
            rig.session?.resolveFinalizes(throwing: exit == 0 ? nil : .failed(code: 7))
            rig.session?.yield(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900))
            await settle()
            #expect(rig.sent.all.count == sent, "\(exit)")
            #expect(rig.controller.isIdle, "\(exit)")
            #expect(!rig.audio.isRunning, "\(exit)")
            #expect(rig.spans.all.count == 1, "\(exit)")
        }
    }

    @Test func aLateFinalizeFailureIsOnlyCounted() async throws {
        let rig = await Self.hungPause(endpoint: false)
        rig.session?.resolveFinalizes(throwing: .failed(code: 7))
        await settle()
        #expect(rig.statuses.all == [.listening])
        #expect(!rig.controller.isIdle)
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        let span = try #require(rig.lastSpan)
        #expect(span.earlyFinalizeFailures == 1)
        #expect(span.outcome == .finalSent)
    }
}
