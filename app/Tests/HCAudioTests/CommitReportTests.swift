import Foundation
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCAudio

/// F094 security MEDIUM (fixed on tap-to-talk): the commit status (`endpointed`, `finishing`, `maxDuration`) is
/// reported with no controller lock held. A slow or re-entrant `onStatus` stalls nothing, and the final still
/// goes out after its commit (it waits on the utterance and the finish sends it). Security LOW (tap-to-talk
/// review): while it waits, the utterance stays current, so an Esc (cancel) still drops it.
extension ListenController {
    /// A final is waiting for its commit report (test-only read).
    var holdsFinal: Bool { lock.withLock { current?.heldFinal != nil } }
}

extension HCAudioTests {
    /// The final arrives while `onStatus(.endpointed)` is still running: the recognizer's end claims the
    /// utterance (no lock wait), and the final is sent only once the commit report returns.
    @Test func aSlowCommitReportBlocksNothingAndTheFinalFollowsIt() async throws {
        let rig = Rig()
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("add milk", startMs: 0, endMs: 500))
        let session = try #require(rig.session)
        let sawHeld = Flag()
        let finalsDuringReport = Box<Int>()
        rig.statusHook = { [controller = rig.controller, sent = rig.sent] status in
            guard status == .endpointed else { return }
            // The recognizer ends now: deliverFinal runs while this report is in progress.
            session.endStream()
            for _ in 0..<2000 where !controller.holdsFinal { usleep(1000) }
            if controller.holdsFinal && !controller.isIdle { sawHeld.set() }
            controller.end()  // re-entrant calls return at once
            controller.tick()
            let finals = sent.all.filter {
                if case .transcript(let body) = $0.body { body.isFinal } else { false }
            }
            finalsDuringReport.add(finals.count)
        }
        rig.pause(8)  // the endpoint commits
        await eventually { rig.finals.count == 1 }
        #expect(sawHeld.isSet)
        #expect(finalsDuringReport.all == [0])  // nothing went out before the commit was reported
        #expect(rig.statuses.all == [.listening, .endpointed, .finished])
        #expect(rig.finals.first?.text == "add milk")
        #expect(!rig.audio.isRunning)
        #expect(rig.controller.isIdle && rig.controller.invariantHolds)
    }

    /// A commit report that blocks (here: until the test lets go) never holds a lock another caller needs.
    @Test func aBlockedCommitReportLeavesTheControllerUsable() async throws {
        let rig = Rig()
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("open notes", startMs: 0, endMs: 500))
        let gate = DispatchSemaphore(value: 0)
        let entered = Flag()
        rig.statusHook = { status in
            guard status == .endpointed else { return }
            entered.set()
            _ = gate.wait(timeout: .now() + 5)
        }
        rig.pause(8)
        await eventually { entered.isSet }
        // While the report is blocked: the lock is free for every other caller.
        #expect(rig.controller.invariantHolds)
        rig.controller.end()
        rig.controller.tick()
        rig.controller.cancel()
        gate.signal()
        await eventually { rig.controller.isIdle }
        await settle()
        #expect(rig.statuses.all.first == .listening)
        #expect(rig.statuses.all.dropFirst().first == .endpointed)
        #expect(rig.finals.isEmpty)  // cancelled before the final: nothing is sent
        #expect(!rig.audio.isRunning)
    }

    /// Esc lands while the final waits for its commit report: the cancel closes the utterance and the held
    /// final is never sent.
    @Test func aCancelWhileTheFinalWaitsDropsIt() async throws {
        let rig = Rig()
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("send it", startMs: 0, endMs: 500))
        let session = try #require(rig.session)
        let gate = DispatchSemaphore(value: 0)
        let entered = Flag()
        rig.statusHook = { status in
            guard status == .endpointed else { return }
            entered.set()
            _ = gate.wait(timeout: .now() + 5)
        }
        rig.pause(8)
        await eventually { entered.isSet }
        session.endStream()
        await eventually { rig.controller.holdsFinal }
        rig.controller.cancel()
        gate.signal()
        await eventually { rig.controller.isIdle }
        await settle()
        #expect(rig.statuses.all == [.listening, .endpointed, .cancelled])
        #expect(rig.finals.isEmpty)
        #expect(!rig.audio.isRunning && rig.controller.invariantHolds)
    }

    /// Tap to start's endpoint: 600 ms of trailing quiet (speed, ADR 0069; was 800), finalising from 300 ms.
    @Test func tapToStartEndsAfterSixHundredMilliseconds() {
        #expect(ListenConfig.tapToStart.endpointing.endpointAfter == .milliseconds(600))
        #expect(EndpointConfig.tapToStartEndpoint == .milliseconds(600))
        #expect(ListenConfig.tapToStart.endpointing.finalizeAfter == .milliseconds(300))
        #expect(ListenConfig.tapToStart.endpointing.validated() == ListenConfig.tapToStart.endpointing)
        #expect(ListenConfig.tapToStart.maxAudio == ListenConfig.standard.maxAudio)
    }
}
