import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// F102 evaluator item 2: `end` / `cancel` racing `begin` (no await between them). The mic is never left
/// running, each id gets one terminal status, and a cancel (seen first or last) means no transcript. Split from
/// VoiceWiringTests (file size).
@Suite struct VoiceWiringRaceTests {
    /// Evaluator item 2: `end` right after `start`, with no await between, so it can arrive before `begin`
    /// reaches the controller. The mic must never be left running; one terminal per id.
    @Test func startThenEndWithNoAwaitNeverLeavesTheMicOpen() async {
        for _ in 0..<30 {
            let rig = VoiceWiringTests.Rig()
            rig.listen(.start)
            rig.listen(.end)
            await VoiceWiringTests.until("terminal") { rig.sent.statuses.contains { $0.1.isTerminal } }
            try? await Task.sleep(for: .milliseconds(5))
            #expect(!rig.audio.isRunning)
            #expect(rig.sent.statuses.filter { $0.1.isTerminal }.count == 1)
            #expect(rig.sent.statuses.allSatisfy { $0.0 == VoiceWiringTests.utt })
        }
    }

    /// Cancel wins: nothing is sent but the statuses, never a transcript.
    @Test func startThenCancelWithNoAwaitClosesTheMicAndSendsNoTranscript() async {
        for _ in 0..<30 {
            let rig = VoiceWiringTests.Rig { _, speech in
                speech.finishResults = [
                    .fake("should never go", startMs: 0, endMs: 100, finalizedThroughMs: 100)
                ]
            }
            rig.listen(.start)
            rig.listen(.cancel)
            await VoiceWiringTests.until("terminal") { rig.sent.statuses.contains { $0.1.isTerminal } }
            try? await Task.sleep(for: .milliseconds(5))
            #expect(!rig.audio.isRunning)
            #expect(rig.sent.transcripts.isEmpty)
            #expect(rig.sent.statuses.filter { $0.1.isTerminal }.map(\.1) == [ListenState.cancelled])
        }
    }

    /// Evaluator LOW: an end after a pending cancel never downgrades it; the utterance stays cancelled.
    @Test func anEndAfterAPendingCancelStaysCancel() async {
        for _ in 0..<20 {
            let rig = VoiceWiringTests.Rig { _, speech in
                speech.finishResults = [.fake("never", startMs: 0, endMs: 100, finalizedThroughMs: 100)]
            }
            rig.listen(.start)
            rig.listen(.cancel)
            rig.listen(.end)
            await VoiceWiringTests.until("terminal") { rig.sent.statuses.contains { $0.1.isTerminal } }
            try? await Task.sleep(for: .milliseconds(5))
            #expect(!rig.audio.isRunning && rig.sent.transcripts.isEmpty)
            let terminals: [ListenState] = rig.sent.statuses.filter { $0.1.isTerminal }.map { $0.1 }
            #expect(terminals == [.cancelled])
        }
    }

    @Test func endThenCancelBeforeBeginCancels() async {
        let rig = VoiceWiringTests.Rig()
        rig.listen(.start)
        rig.listen(.end)
        rig.listen(.cancel)
        await VoiceWiringTests.until("terminal") { rig.sent.statuses.contains { $0.1.isTerminal } }
        try? await Task.sleep(for: .milliseconds(5))
        #expect(!rig.audio.isRunning && rig.sent.transcripts.isEmpty)
    }
}
