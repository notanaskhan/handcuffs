import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// Levels the F094 tests speak in: speech, room quiet, and a soft room noise floor.
enum Loud {
    static let speech = -20
    static let quiet = -70
    static let room = -60
}

extension Rig {
    /// `count` chunks of `ms`, each delivered after the clock moves `ms` (a chunk arrives at its end).
    func chunks(_ count: Int, level: Int?, ms: Int = 100) {
        for _ in 0..<count {
            clock.advance(by: .milliseconds(ms))
            audio.deliver(ms: ms, level: level)
        }
    }

    func speak(_ count: Int, ms: Int = 100) { chunks(count, level: Loud.speech, ms: ms) }
    func pause(_ count: Int, ms: Int = 100) { chunks(count, level: Loud.quiet, ms: ms) }

    /// Yields a result and waits until the controller has applied it.
    func hear(_ result: SpeechResult) async {
        let before = controller.resultsHandled
        session?.yield(result)
        await eventually { controller.resultsHandled > before }
    }

    var finalizes: [FinalizeCall] { session?.finalizeCalls ?? [] }
    var lastSpan: ListenSpan? { spans.all.last }
}

/// F094 test steps 1 and 3 through the controller over the fakes.
extension HCAudioTests {
    /// Test step 1: 600 ms of trailing silence; the final is sent before it ends.
    @Test func trailingSilenceSendsTheFinalBeforeTheSilenceEnds() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(40)
        rig.speech.finalizeTakes = .milliseconds(50)
        rig.speech.finalizeResults = [.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 1300)]
        await rig.listen()
        rig.speak(9)
        await rig.hear(.fake("add milk", startMs: 0, endMs: 900))
        rig.speak(1)
        rig.pause(3)
        await eventually { rig.finalizes.count == 1 }
        #expect(rig.finalizes.map(\.throughUs) == [1_300_000])
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(50))
        await eventually { rig.controller.resultsHandled == 2 }
        rig.clock.advance(by: .milliseconds(50))
        rig.audio.deliver(ms: 100, level: Loud.quiet)
        rig.clock.advance(by: .milliseconds(100))
        rig.audio.deliver(ms: 100, level: Loud.quiet)
        await eventually { rig.log.calls.contains("finish") }
        #expect(rig.clock.now.offset == .milliseconds(1500))
        #expect(rig.log.calls.suffix(2) == ["stop", "finish"])
        #expect(rig.statuses.all == [.listening, .endpointed])
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(40))
        await eventually { rig.finals.count == 1 }
        #expect(rig.sent.all.last?.tsNs == 1_540_000_000)
        #expect(1_540_000_000 < 1_600_000_000)
        #expect(rig.finals.first?.text == "add milk")
        await settle()
        #expect(!rig.audio.isRunning)
        #expect(rig.audio.stopQueues == [ListenQueue.label])
        // The sixth quiet chunk (t = 1600) is never fed; the later release changes nothing.
        rig.clock.advance(by: .milliseconds(60))
        #expect(!rig.audio.deliver(ms: 100, level: Loud.quiet))
        rig.controller.end()
        await settle()
        #expect(rig.finals.count == 1)
        #expect(rig.statuses.all == [.listening, .endpointed, .finished])
        let span = try #require(rig.lastSpan)
        #expect(span.outcome == .finalSent)
        #expect(span.endpointed)
        #expect(span.speechEndUs == 1_000_000)
        #expect(span.sttTailUs == 540_000)
        #expect(span.tailUs == 40_000)
        #expect(span.earlyFinalizations == 1)
        #expect(span.earlyFinalizeFailures == 0)
        #expect(span.speechUs == 1_000_000)
        #expect(span.audioUs == 1_500_000)
    }

    /// The same speech with the endpoint off: nothing until the release.
    @Test func releaseOnlyWaitsForTheRelease() async throws {
        let rig = Rig()
        rig.config.endpointing.endpointAfter = nil
        rig.speech.finishTakes = .milliseconds(40)
        await rig.listen()
        rig.speak(9)
        await rig.hear(.fake("add milk", startMs: 0, endMs: 900))
        rig.speak(1)
        rig.pause(6)
        await eventually { rig.finalizes.count == 1 }
        await settle()
        #expect(rig.finals.isEmpty)
        #expect(rig.statuses.all == [.listening])
        rig.controller.end()
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(40))
        await eventually { rig.finals.count == 1 }
        let span = try #require(rig.lastSpan)
        #expect(rig.sent.all.last?.tsNs == 1_640_000_000)
        #expect(span.sttTailUs == 640_000)
        #expect(span.tailUs == 40_000)
        #expect(!span.endpointed)
        #expect(rig.statuses.all == [.listening, .finishing, .finished])
    }

    /// Test step 3: speech resumes inside the pause; the transcript continues, no final until the release.
    @Test func speechResumingDuringThePauseContinuesTheTranscript() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(40)
        rig.speech.finalizeTakes = .milliseconds(50)
        rig.speech.finalizeResults = [.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 1300)]
        await rig.listen()
        let session = try #require(rig.session)
        rig.speak(9)
        await rig.hear(.fake("add milk", startMs: 0, endMs: 900))
        rig.speak(1)
        rig.pause(3)
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(50))
        await eventually { rig.controller.resultsHandled == 2 }
        rig.clock.advance(by: .milliseconds(50))
        rig.audio.deliver(ms: 100, level: Loud.quiet)  // 400 ms of silence: no endpoint
        rig.speak(5)
        await rig.hear(.fake(" to my note", startMs: 1400, endMs: 1900))
        await settle()
        #expect(rig.finals.isEmpty)
        #expect(rig.statuses.all == [.listening])
        #expect(rig.partials.last?.text == "add milk to my note")
        #expect(session.fed.count == 19)
        rig.clock.advance(by: .milliseconds(100))
        rig.controller.end()
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(40))
        await eventually { rig.finals.count == 1 }
        #expect(rig.finals.first?.text == "add milk to my note")
        #expect(rig.sent.all.last?.tsNs == 2_040_000_000)
        let span = try #require(rig.lastSpan)
        #expect(span.speechEndUs == 1_900_000)
        #expect(span.sttTailUs == 140_000)
        #expect(span.earlyFinalizations == 1)
        #expect(!span.endpointed)
    }

    /// The endpoint is a duration, not a chunk count: 450 ms of 50 ms chunks don't commit, 500 ms do.
    @Test func theEndpointBoundaryIsFiveHundredMilliseconds() async {
        for ms in [50, 100] {
            let rig = Rig()
            await rig.listen()
            rig.speak(4, ms: ms)
            await rig.hear(.fake("add", startMs: 0, endMs: 200))
            rig.pause(500 / ms - 1, ms: ms)
            await settle()
            #expect(!rig.statuses.all.contains(.endpointed), "\(ms)")
            rig.pause(1, ms: ms)
            await eventually { rig.finals.count == 1 }
            #expect(rig.statuses.all.contains(.endpointed), "\(ms)")
        }
    }

    @Test func aSecondPauseFinalizesAgainBeforeItEndpoints() async throws {
        let rig = Rig()
        await rig.listen()
        rig.speak(3)
        await rig.hear(.fake("add", startMs: 0, endMs: 300))
        rig.pause(3)
        await eventually { rig.finalizes.count == 1 }
        rig.speak(2)
        rig.pause(3)
        await eventually { rig.finalizes.count == 2 }
        #expect(rig.finals.isEmpty)
        rig.pause(2)
        await eventually { rig.finals.count == 1 }
        #expect(rig.finalizes.map(\.throughUs) == [600_000, 1_100_000])
        #expect(rig.lastSpan?.earlyFinalizations == 2)
    }

    /// A cough (energy, no words) never commits an empty transcript while the key is held.
    @Test func noWordsNeverEndpoint() async {
        let rig = Rig()
        await rig.listen()
        rig.speak(2)
        rig.pause(8)
        await eventually { rig.finalizes.count == 1 }
        await settle()
        #expect(rig.statuses.all == [.listening])
        #expect(!rig.controller.isIdle)
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        #expect(rig.finals.first?.text == "")
    }

    @Test func leadingSilenceNeverCounts() async {
        let rig = Rig()
        await rig.listen()
        rig.pause(20)
        rig.speak(3)
        await rig.hear(.fake("add", startMs: 2000, endMs: 2300))
        rig.pause(2)
        await settle()
        #expect(rig.finalizes.isEmpty)
        rig.pause(1)
        await eventually { rig.finalizes.count == 1 }
        rig.pause(2)
        await eventually { rig.finals.count == 1 }
        #expect(rig.statuses.all.contains(.endpointed))
    }

    @Test func tooLittleSpeechNeverCounts() async {
        let rig = Rig()
        await rig.listen()
        rig.speak(1, ms: 50)
        await rig.hear(.fake("a", startMs: 0, endMs: 50))
        rig.pause(12, ms: 50)
        await settle()
        #expect(rig.finalizes.isEmpty)
        #expect(rig.statuses.all == [.listening])
    }

    /// Rev 2 item 1: a zero chunk before room noise must not drag the floor down to −90.
    @Test func digitalSilenceBeforeRoomNoiseStillEndpoints() async {
        let rig = Rig()
        await rig.listen()
        rig.chunks(1, level: AudioLevel.silence)
        rig.chunks(5, level: Loud.room)
        rig.speak(5)
        await rig.hear(.fake("add", startMs: 600, endMs: 1100))
        rig.chunks(3, level: Loud.room)
        await eventually { rig.finalizes.count == 1 }
        rig.chunks(2, level: Loud.room)
        await eventually { rig.finals.count == 1 }
        #expect(rig.statuses.all.contains(.endpointed))
        #expect(rig.lastSpan?.sttTailUs == 500_000)
    }

    /// Rev 2 item 5: an endpoint not above the finalize point is release-only.
    @Test func anInvalidEndpointIsReleaseOnly() async {
        let rig = Rig()
        rig.config.endpointing.endpointAfter = .milliseconds(200)
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add", startMs: 0, endMs: 500))
        rig.pause(10)
        await eventually { rig.finalizes.count == 1 }
        await settle()
        #expect(rig.finals.isEmpty)
        #expect(rig.statuses.all == [.listening])
    }
}
