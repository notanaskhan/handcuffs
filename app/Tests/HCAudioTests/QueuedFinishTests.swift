import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// F094 build finding: the finish an endpoint (or the cap) queues on the audio queue can run after its
/// utterance already ended (the recognizer ended its stream and the final went out) and after the next
/// utterance started. It must then do nothing: no status, no `audio.stop()`.
extension HCAudioTests {
    @Test func aStaleQueuedFinishNeitherStopsTheNextMicNorReports() async throws {
        let rig = Rig()
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add", startMs: 0, endMs: 500))
        let first = try #require(rig.session)
        rig.audioQueue.suspend()
        rig.pause(5)  // the endpoint commits; its finish is queued and held
        first.endStream()  // the recognizer ends early: the final goes out first
        await eventually { rig.finals.count == 1 }
        // The commit is reported before its final, and the mic is off once the utterance is over.
        #expect(rig.statuses.all == [.listening, .endpointed, .finished])
        #expect(!rig.audio.isRunning)
        #expect(rig.controller.isIdle)
        // Utterance 2 starts while the old finish is still queued.
        #expect(await rig.controller.begin() == .listening)
        #expect(rig.audio.isRunning)
        let stops = rig.log.calls.filter { $0 == "stop" }.count
        rig.audioQueue.resume()
        await settle()
        #expect(rig.audio.isRunning)
        #expect(rig.log.calls.filter { $0 == "stop" }.count == stops)
        #expect(!rig.log.calls.contains("finish"))
        #expect(rig.statuses.all == [.listening, .endpointed, .finished, .listening])
        #expect(rig.finals.count == 1)
        // Utterance 2 still works end to end.
        rig.controller.end()
        await eventually { rig.finals.count == 2 }
        #expect(!rig.audio.isRunning)
    }

    /// The same race through the 30 s cap.
    @Test func aStaleQueuedCapFinishNeitherStopsTheNextMicNorReports() async throws {
        let rig = Rig()
        await rig.listen()
        let first = try #require(rig.session)
        rig.audioQueue.suspend()
        for _ in 0..<300 { rig.audio.deliver(ms: 100) }
        first.endStream()
        await eventually { rig.finals.count == 1 }
        #expect(rig.statuses.all == [.listening, .maxDuration, .finished])
        #expect(!rig.audio.isRunning)
        #expect(await rig.controller.begin() == .listening)
        rig.audioQueue.resume()
        await settle()
        #expect(rig.audio.isRunning)
        #expect(rig.statuses.all == [.listening, .maxDuration, .finished, .listening])
    }

    /// A cancel that lands before the queued finish runs: the finish reports nothing after `.cancelled`.
    @Test func aQueuedFinishAfterACancelReportsNothing() async {
        let rig = Rig()
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add", startMs: 0, endMs: 500))
        rig.audioQueue.suspend()
        rig.pause(5)
        rig.controller.cancel()
        rig.audioQueue.resume()
        await settle()
        // The commit never got its finish, so it is never reported: the utterance simply ends cancelled.
        #expect(rig.statuses.all == [.listening, .cancelled])
        #expect(!rig.log.calls.contains("finish"))
        #expect(rig.sent.all.count == 1)
        #expect(!rig.audio.isRunning)
    }
}
