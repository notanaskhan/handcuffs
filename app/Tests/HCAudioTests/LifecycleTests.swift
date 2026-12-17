import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// Caps, timeouts, failures and late chunks (contract "Listening state", Rev 2 items 2–4, backstop).
extension HCAudioTests {
    @Test func thirtySecondsOfAudioEndsTheUtteranceWithAFinal() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        for _ in 0..<299 { rig.audio.deliver(ms: 100) }
        #expect(!rig.log.calls.contains("finish"))
        rig.audio.deliver(ms: 100)
        await eventually { rig.finals.count == 1 }
        #expect(rig.statuses.all.contains(.maxDuration))
        #expect(rig.statuses.all.last == .finished)
        #expect(session.fedFrames == 300 * 1600)
        #expect(rig.spans.all.last?.audioUs == 30_000_000)
        // The mic stopped: more audio isn't delivered or fed.
        #expect(!rig.audio.deliver(ms: 100))
    }

    @Test func theClockBackstopEndsAStalledMic() async {
        let rig = Rig()
        await rig.listen()
        rig.clock.advance(by: .milliseconds(31_999))
        rig.controller.tick()
        #expect(!rig.log.calls.contains("finish"))
        rig.clock.advance(by: .milliseconds(1))
        rig.controller.tick()
        await eventually { rig.finals.count == 1 }
        #expect(rig.finals.first?.text == "")
        #expect(rig.statuses.all.contains(.maxDuration))
    }

    @Test func finalizeTimeoutCancelsAndSendsNoFinal() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(5000)
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(.fake("add milk", startMs: 0, endMs: 900))
        await eventually { rig.partials.count == 1 }
        rig.controller.end()
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(1499))
        rig.controller.tick()
        #expect(!rig.log.calls.contains("cancel"))
        rig.clock.advance(by: .milliseconds(1))
        rig.controller.tick()
        await eventually { rig.log.calls.contains("cancel") }
        rig.clock.advance(by: .milliseconds(4000))
        await settle()
        #expect(rig.finals.isEmpty)
        #expect(rig.statuses.all.last == .timedOut)
        #expect(rig.spans.all.last?.outcome == .timedOut)
    }

    @Test func audioInterruptionCancelsAndSendsNothingMore() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        rig.audio.interrupt(.configurationChanged)
        await eventually { rig.log.calls.contains("cancel") }
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await settle()
        #expect(rig.sent.all.isEmpty)
        #expect(rig.statuses.all.last == .audioFailed(code: AudioBackendError.configurationChanged.code))
    }

    @Test func aFailingResultsStreamCancelsAndSendsNothingMore() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await eventually { rig.partials.count == 1 }
        session.failStream(.failed(code: 42))
        await eventually { rig.statuses.all.last == .speechFailed(code: 42) }
        #expect(rig.finals.isEmpty)
        #expect(!rig.audio.isRunning)
    }

    /// Rev 2 item 2: the stream ending on its own while listening is a failure, never a final.
    @Test func aResultsStreamEndingEarlyIsAFailureNotAFinal() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await eventually { rig.partials.count == 1 }
        rig.clock.advance(by: .milliseconds(200))
        session.yield(.fake("add milk", startMs: 0, endMs: 900))
        await eventually { rig.partials.count == 2 }
        session.endStream()
        await eventually { rig.statuses.all.last == .speechFailed(code: ListenStatus.endedEarly) }
        #expect(rig.finals.isEmpty)
        #expect(!rig.audio.isRunning)
        #expect(rig.log.calls.contains("cancel"))
        let fed = session.fed.count
        rig.audio.lateChunks = true
        rig.audio.deliver(ms: 100)
        #expect(session.fed.count == fed)
        #expect(ListenStatus.endedEarly == -1)
    }

    @Test func timeOverflowIsASpeechFailure() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(
            SpeechResult(
                rangeStart: RawTime(micros: 0),
                rangeEnd: RawTime(
                    value: Int64.max, timescale: 1, isValid: true, isIndefinite: false,
                    isPositiveInfinity: false,
                    isNegativeInfinity: false),
                finalizedThrough: RawTime(micros: 0), text: "x", confidences: []))
        await eventually { rig.statuses.all.last == .speechFailed(code: ListenStatus.timeOverflow) }
        #expect(rig.sent.all.isEmpty)
        #expect(ListenStatus.timeOverflow == -2)
    }

    @Test func ignoredResultsAreCountedInTheSpan() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900))
        session.yield(.fake("late", startMs: 100, endMs: 950))
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        #expect(rig.spans.all.last?.resultsIgnored == 1)
        #expect(rig.finals.first?.text == "add milk")
    }

    /// Rev 2 item 4: chunks after end or cancel are neither fed nor counted.
    @Test func chunksAfterEndAreNotFedOrCounted() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(50)
        rig.audio.lateChunks = true
        await rig.listen()
        let session = try #require(rig.session)
        rig.audio.deliver(ms: 100)
        session.yield(.fake("add", startMs: 0, endMs: 100, finalizedThroughMs: 100))
        rig.controller.end()
        rig.audio.deliver(ms: 100)
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(50))
        await eventually { rig.finals.count == 1 }
        #expect(session.fed.count == 1)
        #expect(rig.spans.all.last?.audioUs == 100_000)
        #expect(rig.finals.first?.audioEndUs == 100_000)
    }

    @Test func chunksAfterCancelAreNotFedOrCounted() async throws {
        let rig = Rig()
        rig.audio.lateChunks = true
        await rig.listen()
        let session = try #require(rig.session)
        rig.audio.deliver(ms: 100)
        rig.controller.cancel()
        rig.audio.deliver(ms: 100)
        await eventually { rig.spans.all.count == 1 }
        #expect(session.fed.count == 1)
        #expect(rig.spans.all.last?.audioUs == 100_000)
        #expect(rig.spans.all.last?.outcome == .cancelled)
        #expect(rig.sent.all.isEmpty)
    }

    @Test func aChunkFromThePreviousUtteranceIsDropped() async throws {
        let rig = Rig()
        await rig.listen()
        let first = try #require(rig.session)
        rig.controller.cancel()
        await eventually { rig.log.calls.contains("cancel") }
        await rig.listen()
        let second = try #require(rig.session)
        #expect(first !== second)
        rig.audio.deliver(viaStart: 0, ms: 100)
        #expect(first.fed.isEmpty)
        #expect(second.fed.isEmpty)
        rig.audio.deliver(ms: 100)
        #expect(second.fed.count == 1)
    }

    @Test func aFailedSendIsCountedNotRetried() async throws {
        let rig = Rig()
        rig.sendSucceeds = false
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await eventually { rig.sent.all.count == 1 }
        rig.controller.end()
        await eventually { rig.sent.all.count == 2 }
        await eventually { rig.spans.all.count == 1 }
        #expect(rig.spans.all.last?.sendFailures == 2)
        #expect(rig.spans.all.last?.partialsSent == 0)
    }
}
