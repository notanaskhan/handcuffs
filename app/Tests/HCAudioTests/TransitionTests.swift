import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// Evaluator delta: the running guard after `audio.start`, every event in every phase, the tap-thread stop,
/// and the evaluator's interrupt-inside-start probe.
extension HCAudioTests {
    // MARK: - The running guard after audio.start (M2b)

    @Test func theLatchSetInsideStartStopsTheMicAndEndsIdle() async {
        let rig = Rig()
        let latch = rig.latch
        rig.audio.duringStart = { latch.set() }
        #expect(await rig.controller.begin() == .stopped)
        await settle()
        #expect(rig.log.calls.suffix(3) == ["start", "stop", "cancel"])
        #expect(!rig.audio.isRunning)
        #expect(rig.sent.all.isEmpty)
        #expect(rig.controller.isIdle)
    }

    @Test func aCancelInsideStartStopsTheMicAndEndsIdle() async {
        let rig = Rig()
        let controller = rig.controller
        rig.audio.duringStart = { controller.cancel() }
        #expect(await controller.begin() == .cancelled)
        await settle()
        #expect(rig.log.calls.suffix(3) == ["start", "stop", "cancel"])
        #expect(!rig.audio.isRunning)
        #expect(rig.sent.all.isEmpty)
        #expect(controller.isIdle)
        rig.audio.duringStart = nil
        #expect(await controller.begin() == .listening)
    }

    // MARK: - The evaluator's probe: an interrupt inside start, then every way out

    @Test func anInterruptInsideStartThenEveryWayOutLeavesNoMic() async {
        for exit in 0..<3 {
            let rig = Rig()
            rig.audio.interruptDuringStart = .configurationChanged
            _ = await rig.controller.begin()
            switch exit {
            case 0: rig.controller.end()
            case 1: rig.controller.cancel()
            default: rig.controller.stopNow()
            }
            await settle()
            #expect(!rig.audio.isRunning, "\(exit)")
            #expect(rig.controller.isIdle, "\(exit)")
            rig.audio.interruptDuringStart = nil
            #expect(await rig.controller.begin() != .refused(.busy), "\(exit)")
        }
    }

    // MARK: - The engine is never stopped from inside its own tap

    @Test func theAudioCapStopsTheMicOffTheTapThread() async {
        let rig = Rig()
        await rig.listen()
        for _ in 0..<300 { rig.audio.deliver(ms: 100) }
        await eventually { rig.finals.count == 1 }
        #expect(rig.audio.stopQueues == [ListenQueue.label])
    }

    @Test func aLatchSeenOnAChunkStopsTheMicOffTheTapThread() async {
        let rig = Rig()
        await rig.listen()
        rig.latch.set()
        rig.audio.deliver(ms: 100)
        await eventually { rig.controller.isIdle }
        await settle()
        #expect(rig.audio.stopQueues == [ListenQueue.label])
    }

    @Test func anInterruptStopsTheMicOffTheCallbackThread() async {
        let rig = Rig()
        await rig.listen()
        rig.audio.interrupt(.failed(code: 5))
        await eventually { rig.controller.isIdle }
        await settle()
        #expect(rig.audio.stopQueues == [ListenQueue.label])
    }

    // MARK: - Every event in every phase

    enum Phase: CaseIterable, Sendable { case idle, starting, listening, finishing }

    enum Event: CaseIterable, Sendable {
        case begin, startOK, interrupt, chunk, result, streamEnd, end, cancel, stopNow, latchTick, timeout
    }

    /// Puts a rig in `phase`. A begin still pending (starting) is returned so the test can finish it.
    private static func rig(in phase: Phase) async -> (Rig, Task<ListenStatus, Never>?) {
        let rig = Rig()
        rig.speech.finishTakes = .seconds(5)
        switch phase {
        case .idle: return (rig, nil)
        case .starting:
            rig.speech.startTakes = .milliseconds(80)
            let controller = rig.controller
            let begin = Task { await controller.begin() }
            await eventually { rig.clock.sleeping == 1 }
            return (rig, begin)
        case .listening:
            await rig.listen()
        case .finishing:
            await rig.listen()
            rig.controller.end()
            await eventually { rig.clock.sleeping == 1 }
        }
        return (rig, nil)
    }

    private static func fire(_ event: Event, on rig: Rig) {
        switch event {
        case .begin: Task { [controller = rig.controller] in _ = await controller.begin() }
        case .startOK: rig.clock.advance(by: .milliseconds(80))
        case .interrupt: rig.audio.interrupt(.configurationChanged)
        case .chunk: rig.audio.deliver(ms: 100)
        case .result: rig.session?.yield(.fake("add", startMs: 0, endMs: 400))
        case .streamEnd: rig.session?.endStream()
        case .end: rig.controller.end()
        case .cancel: rig.controller.cancel()
        case .stopNow: rig.controller.stopNow()
        case .latchTick:
            rig.latch.set()
            rig.controller.tick()
        case .timeout:
            rig.clock.advance(by: .milliseconds(1500))
            rig.controller.tick()
        }
    }

    @Test(arguments: Phase.allCases, Event.allCases)
    func everyEventInEveryPhaseKeepsTheInvariants(phase: Phase, event: Event) async {
        let (rig, pending) = await Self.rig(in: phase)
        Self.fire(event, on: rig)
        await settle()
        // Let a pending start finish (or abort), then check.
        rig.clock.advance(by: .milliseconds(100))
        _ = await pending?.value
        await settle()
        #expect(rig.controller.invariantHolds)
        if rig.controller.isIdle { #expect(!rig.audio.isRunning) }
        guard [.cancel, .stopNow, .latchTick].contains(event) else { return }
        // After a cancel or a stop nothing more is sent, whatever the backends still do.
        let sent = rig.sent.all.count
        rig.session?.yield(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900))
        rig.audio.deliver(ms: 100)
        rig.session?.endStream()
        rig.controller.tick()
        await settle()
        #expect(rig.sent.all.count == sent)
        #expect(rig.controller.isIdle)
        #expect(!rig.audio.isRunning)
    }
}
