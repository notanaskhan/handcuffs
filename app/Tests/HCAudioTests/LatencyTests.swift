import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// Latency budgets B1–B6 on the manual clock, plus one wall-clock sanity check.
extension HCAudioTests {
    /// B1: a result is sent at the clock instant it arrives.
    @Test func resultToSendAddsNoClockTime() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        rig.clock.advance(by: .milliseconds(340))
        session.yield(.fake("add", startMs: 0, endMs: 300))
        await eventually { rig.sent.all.count == 1 }
        #expect(rig.sent.all.first?.tsNs == 340_000_000)
        #expect(rig.spans.all.isEmpty)
        rig.controller.end()
        await eventually { rig.spans.all.count == 1 }
        #expect(rig.spans.all.first?.firstPartialUs == 340_000)
    }

    /// B2 + B3: end stops the mic and starts finishing at once; the tail is exactly the recognizer's.
    @Test func endToFinalIsExactlyTheRecognizersTail() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(120)
        await rig.listen()
        rig.clock.advance(by: .milliseconds(700))
        rig.controller.end()
        await eventually { rig.log.calls.contains("finish") }
        #expect(rig.log.calls.suffix(2) == ["stop", "finish"])
        #expect(rig.clock.now.offset == .milliseconds(700))
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(120))
        await eventually { rig.finals.count == 1 }
        #expect(rig.sent.all.last?.tsNs == 820_000_000)
        #expect(rig.spans.all.first?.tailUs == 120_000)
    }

    /// B5: begin → mic running with no added time; a slow session start is measured exactly.
    @Test func beginToAudioIsMeasured() async {
        let fast = Rig()
        await fast.listen()
        fast.controller.cancel()
        await eventually { fast.spans.all.count == 1 }
        #expect(fast.spans.all.first?.startUs == 0)

        let slow = Rig()
        slow.speech.startTakes = .milliseconds(80)
        let begin = Task { await slow.controller.begin() }
        await eventually { slow.clock.sleeping == 1 }
        slow.clock.advance(by: .milliseconds(80))
        #expect(await begin.value == .listening)
        slow.controller.cancel()
        await eventually { slow.spans.all.count == 1 }
        #expect(slow.spans.all.first?.startUs == 80_000)
    }

    /// B6: at most one partial per 100 ms, identical text dropped, the final never held back.
    @Test func partialsAreRateLimitedAndTheFinalIsNot() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        var handled = 0
        func feed(_ result: SpeechResult, after ms: Int) async {
            rig.clock.advance(by: .milliseconds(ms))
            session.yield(result)
            handled += 1
            await eventually { rig.controller.resultsHandled == handled }
        }
        await feed(.fake("a", startMs: 0, endMs: 100), after: 0)
        await feed(.fake("ad", startMs: 0, endMs: 200), after: 99)
        await feed(.fake("add", startMs: 0, endMs: 300), after: 1)
        await feed(.fake("add", startMs: 0, endMs: 300), after: 50)
        await feed(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900), after: 10)
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        #expect(rig.partials.map(\.text) == ["a", "add"])
        #expect(rig.finals.first?.text == "add milk")
        #expect(rig.spans.all.first?.partialsDropped == 3)
    }

    /// Wall clock: 500 results through the controller, minimum of 3 runs, ≤ 200 ms in a debug build.
    @Test func manyResultsAreCheap() async throws {
        var best = Duration.seconds(60)
        for _ in 0..<3 {
            let rig = Rig()
            rig.config.partialInterval = .zero
            await rig.listen()
            let session = try #require(rig.session)
            let started = ContinuousClock.now
            for index in 0..<500 {
                rig.clock.advance(by: .milliseconds(100))
                session.yield(.fake("word \(index)", startMs: 0, endMs: Int64(index + 1) * 10))
            }
            await eventually { rig.partials.count == 500 }
            best = min(best, ContinuousClock.now - started)
        }
        #expect(best <= .milliseconds(200), "\(best)")
    }
}
