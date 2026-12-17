import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// F094: F093's transition table with the pause and the endpoint added (contract "State machine" + Rev 2
/// item 6). 6 setups × 16 events.
extension HCAudioTests {
    enum EndpointPhase: CaseIterable, Sendable {
        case idle, starting, listening, pausing, finishing, endpointed
    }

    enum EndpointEvent: CaseIterable, Sendable {
        case begin, startOK, interrupt, chunk, result, streamEnd, end, cancel, stopNow, latchTick, timeout
        case speechChunk, quietChunk, quietToEndpoint, finalizeDone, finalizeFails
    }

    /// Statuses that commit an utterance to a final.
    static let commits: [ListenStatus] = [.finishing, .endpointed, .maxDuration]

    /// A rig in `phase`; a pending begin (starting) is returned so the test can finish it. Every finalize
    /// hangs until the test resolves it; every finish takes 5 s.
    private static func endpointRig(in phase: EndpointPhase) async -> (Rig, Task<ListenStatus, Never>?) {
        let rig = Rig()
        rig.speech.finishTakes = .seconds(5)
        rig.speech.finalizeHangs = true
        rig.speech.finalizeResults = [.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900)]
        switch phase {
        case .idle: return (rig, nil)
        case .starting:
            rig.speech.startTakes = .milliseconds(80)
            let controller = rig.controller
            let begin = Task { await controller.begin() }
            await eventually { rig.clock.sleeping == 1 }
            return (rig, begin)
        case .listening, .pausing, .finishing, .endpointed:
            await rig.listen()
            rig.speak(2)
            await rig.hear(.fake("add", startMs: 0, endMs: 200))
        }
        switch phase {
        case .pausing:
            rig.pause(3)
            await eventually { rig.session?.pendingFinalizes == 1 }
        case .finishing:
            rig.controller.end()
            await eventually { rig.clock.sleeping == 1 }
        case .endpointed:
            rig.pause(5)
            await eventually { rig.statuses.all.contains(.endpointed) && rig.clock.sleeping == 1 }
        default: break
        }
        return (rig, nil)
    }

    private static func fire(_ event: EndpointEvent, on rig: Rig) {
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
        case .speechChunk: rig.speak(1)
        case .quietChunk: rig.pause(1)
        case .quietToEndpoint: rig.pause(5)
        case .finalizeDone: rig.session?.resolveFinalizes(throwing: nil)
        case .finalizeFails: rig.session?.resolveFinalizes(throwing: .failed(code: 9))
        }
    }

    /// Finals per utterance ≤ 1, and (once settled) never more finals than commits. The commit status of
    /// an endpoint or the cap is reported from the audio queue, so a final the recognizer ends early can
    /// overtake it: the commit itself (the phase change) happened first, under the lock.
    static func checkFinals(_ rig: Rig, _ note: String, settled: Bool = true) {
        let byID = Dictionary(grouping: rig.finals, by: \.utteranceId)
        #expect(byID.values.allSatisfy { $0.count == 1 }, "\(note)")
        guard settled else { return }
        let commits = rig.statuses.all.filter { Self.commits.contains($0) }.count
        #expect(rig.finals.count <= commits, "\(note)")
    }

    @Test(arguments: EndpointPhase.allCases, EndpointEvent.allCases)
    func everyEndpointEventInEveryPhaseKeepsTheInvariants(phase: EndpointPhase, event: EndpointEvent) async {
        let (rig, pending) = await Self.endpointRig(in: phase)
        let finalsBefore = rig.finals.count
        Self.fire(event, on: rig)
        await settle()
        rig.clock.advance(by: .milliseconds(100))
        _ = await pending?.value
        await settle()
        let note = "\(phase) \(event)"
        #expect(rig.controller.invariantHolds, "\(note)")
        if rig.controller.isIdle { #expect(!rig.audio.isRunning, "\(note)") }
        Self.checkFinals(rig, note)
        // Rev 2 item 6: whenever an endpoint was reached, the mic is off and was stopped on the audio queue.
        if rig.statuses.all.contains(.endpointed) {
            #expect(!rig.audio.isRunning, "\(note)")
            #expect(rig.audio.stopQueues.contains(ListenQueue.label), "\(note)")
        }
        if phase == .endpointed && event == .end { #expect(rig.finals.count == finalsBefore, "\(note)") }
        guard [.cancel, .stopNow, .latchTick].contains(event) else { return }
        // After a cancel or a stop nothing more is sent, whatever the backends (and a late finalize) do.
        let sent = rig.sent.all.count
        rig.session?.resolveFinalizes(throwing: nil)
        rig.session?.resolveFinalizes(throwing: .failed(code: 9))
        rig.session?.yield(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900))
        rig.speak(1)
        rig.pause(5)
        rig.session?.endStream()
        rig.controller.tick()
        await settle()
        #expect(rig.sent.all.count == sent, "\(note)")
        #expect(rig.controller.isIdle, "\(note)")
        #expect(!rig.audio.isRunning, "\(note)")
    }
}
