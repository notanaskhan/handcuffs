import Darwin
import Foundation
import HCAudio
import HCAudioTestSupport
import HCClient
import HCProtocol
import HCStop
import HCStopTestSupport
import Testing

/// Tap to start (ADR 0068): the client's listen-only stop tap forwards each user Esc (not auto-repeat, not a key
/// this process posted) to the voice wiring, which cancels the open utterance: the mic closes and no final is
/// sent. One Esc is never a stop; two still are, and the stop closes the mic as before.
@Suite(.serialized) struct VoiceEscapeTests {
    private static let me = Int64(getpid())

    final class Count: @unchecked Sendable {
        private let lock = NSLock()
        private var value = 0
        var n: Int { lock.withLock { value } }
        func bump() { lock.withLock { value += 1 } }
    }

    @Test func theTapForwardsUserEscOnly() {
        let tap = TapRig()
        let escapes = Count()
        tap.monitor.onEscape = { escapes.bump() }
        tap.monitor.start()
        tap.tap.deliver(.keyDown(KeyDown(keycode: 53, autorepeat: false, sourcePID: 0)))
        #expect(escapes.n == 1 && !tap.latch.isStopped)
        tap.tap.deliver(.keyDown(KeyDown(keycode: 53, autorepeat: true, sourcePID: 0)))  // auto-repeat
        tap.tap.deliver(.keyDown(KeyDown(keycode: 53, autorepeat: false, sourcePID: Self.me)))  // ours
        tap.tap.deliver(.keyDown(KeyDown(keycode: 9, autorepeat: false, sourcePID: 0)))  // V
        tap.tap.deliver(.mouseDown(sourcePID: 0))
        #expect(escapes.n == 1)
    }

    @Test func escCancelsTheOpenUtteranceAndNoFinalIsSent() async {
        let rig = VoiceWiringTests.Rig { _, speech in
            speech.finishResults = [.fake("delete it", startMs: 0, endMs: 500, finalizedThroughMs: 500)]
        }
        rig.listen(.start)
        await VoiceWiringTests.until("listening") { rig.audio.isRunning }
        rig.wiring.escape()
        await VoiceWiringTests.until("cancelled") { rig.sent.statuses.contains { $0.1 == .cancelled } }
        #expect(!rig.audio.isRunning)
        #expect(rig.sent.transcripts.allSatisfy { !$0.isFinal })
        #expect(rig.sent.statuses.map(\.1) == [.listening, .cancelled])
        #expect(rig.sent.statuses.allSatisfy { $0.0 == VoiceWiringTests.utt })
    }

    @Test func escWithNothingOpenDoesNothing() async {
        let rig = VoiceWiringTests.Rig()
        rig.wiring.escape()
        try? await Task.sleep(for: .milliseconds(20))
        #expect(rig.sent.all.isEmpty && !rig.audio.isRunning)
    }

    @Test func escDuringTheStartWinsOverIt() async {
        let rig = VoiceWiringTests.Rig()
        rig.listen(.start)
        rig.wiring.escape()  // may land before begin reaches the controller: recorded, applied on listening
        await VoiceWiringTests.until("cancelled") { rig.sent.statuses.contains { $0.1 == .cancelled } }
        try? await Task.sleep(for: .milliseconds(20))
        #expect(!rig.audio.isRunning && rig.sent.transcripts.isEmpty)
    }

    @Test func theClientWiresTheTapsEscToVoice() throws {
        let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("Sources/HCClient/ClientApp.swift")
        let code = try String(contentsOf: url, encoding: .utf8)
        #expect(code.contains("monitor.onEscape = { voice.escape() }"))
    }
}
