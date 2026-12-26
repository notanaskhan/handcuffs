import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// ADR 0088: the client's bounded cloud audio queue (drop oldest, never block, hold off on a socket backlog so
/// the heartbeat always gets through), keyterms, and the wiring from `listen.stream` to the brain socket.
@Suite struct CloudAudioSenderTests {
    static let utt = "utt_K3m9Q2x7Z1b5N8c4V6d0"

    final class Gate: @unchecked Sendable {
        private let lock = NSLock()
        private var value = 0
        var backlog: Int {
            get { lock.withLock { value } }
            set { lock.withLock { value = newValue } }
        }
    }

    static func sender(_ sent: VoiceWiringTests.Sent, gate: Gate, terms: [String] = ["Safari"])
        -> CloudAudioSender
    {
        CloudAudioSender(
            send: { sent.add($0) }, backlog: { gate.backlog }, keyterms: { terms }, uptimeNs: { 1 })
    }

    static func frame(_ seq: Int) -> CloudAudioEvent {
        .frame(utteranceId: utt, seq: seq, pcm: Data(repeating: UInt8(seq & 0xFF), count: 2_560))
    }

    @Test func sendsBeginFramesAndEndInOrder() {
        let sent = VoiceWiringTests.Sent()
        let sender = Self.sender(sent, gate: Gate(), terms: ["Safari", "safari", "a\nb", "Sam"])
        sender.accept(.begin(utteranceId: Self.utt))
        sender.accept(Self.frame(0))
        sender.accept(.end(utteranceId: Self.utt))
        sender.flush()
        let bodies = sent.all.map(\.body)
        #expect(bodies.count == 3)
        #expect(bodies[0] == .audioBegin(AudioBeginBody(utteranceId: Self.utt, keyterms: ["Safari", "Sam"])))
        guard case .audioFrame(let frame) = bodies[1] else {
            Issue.record("no frame")
            return
        }
        #expect(Data(base64Encoded: frame.pcm)?.count == 2_560 && frame.seq == 0)
        #expect(bodies[2] == .audioEnd(AudioEndBody(utteranceId: Self.utt, dropped: 0)))
        #expect(sent.all.allSatisfy { $0.agent == HCMessage.sessionAgent })
        for message in sent.all { #expect((try? message.encodeCanonical()) != nil) }  // schema-valid
        #expect(!String(describing: frame).contains(frame.pcm.prefix(8)))  // redacted
    }

    @Test func aBacklogHoldsAudioAndTheQueueDropsTheOldestFrames() async {
        let sent = VoiceWiringTests.Sent()
        let gate = Gate()
        gate.backlog = CloudAudioSender.maxBacklogBytes + 1  // the socket is busy: nothing more goes
        let sender = Self.sender(sent, gate: gate)
        sender.accept(.begin(utteranceId: Self.utt))
        for seq in 0..<(CloudAudioSender.capacity + 10) { sender.accept(Self.frame(seq)) }
        sender.accept(.end(utteranceId: Self.utt))
        sender.flush()
        #expect(sent.all.isEmpty)
        #expect(sender.droppedTotal == 10)
        gate.backlog = 0
        for _ in 0..<500 where sender.waiting > 0 { try? await Task.sleep(for: .milliseconds(2)) }
        sender.flush()
        let frames = sent.all.compactMap { if case .audioFrame(let f) = $0.body { f.seq } else { nil } }
        #expect(frames.count == CloudAudioSender.capacity && frames.first == 10)  // oldest ten gone
        #expect(sent.all.last?.body == .audioEnd(AudioEndBody(utteranceId: Self.utt, dropped: 10)))
        guard case .audioBegin = sent.all.first?.body else {
            Issue.record("begin was dropped")
            return
        }
    }

    @Test func acceptNeverBlocksOnASlowSocket() {
        let gate = Gate()
        gate.backlog = Int.max
        let sender = Self.sender(VoiceWiringTests.Sent(), gate: gate)
        let start = DispatchTime.now().uptimeNanoseconds
        for seq in 0..<1_000 { sender.accept(Self.frame(seq)) }
        #expect(DispatchTime.now().uptimeNanoseconds - start < 500_000_000)
        #expect(sender.waiting == CloudAudioSender.capacity)
    }

    @Test func keytermsAreAppsThenFirstNamesCappedAtFifty() {
        let apps = (0..<80).map { "App \($0)" }
        let source = KeytermSource(apps: { apps }, names: { limit in Array(["Sam", "Priya"].prefix(limit)) })
        #expect(source.current() == ["Housefly"])  // the first call starts a refresh and never waits for it
        source.settle()
        let terms = source.current()
        #expect(terms.count == 50 && terms.first == "Housefly" && terms.suffix(2) == ["Sam", "Priya"])
        let noContacts = KeytermSource(apps: { ["Notes"] }, names: { _ in [] })
        _ = noContacts.current()
        noContacts.settle()
        #expect(noContacts.current() == ["Housefly", "Notes"])
    }

    @Test func listenStreamTurnsTheTapOnForThatUtteranceOnly() async {
        let rig = VoiceWiringTests.Rig()
        let sent = VoiceWiringTests.Sent()
        let sender = Self.sender(sent, gate: Gate())
        rig.wiring.enableCloud(sender)
        rig.wiring.handle(.listen(tsNs: 1, utteranceId: Self.utt, op: .start, stream: true))
        for _ in 0..<500 where !rig.sent.statuses.contains(where: { $0.1 == .listening }) {
            try? await Task.sleep(for: .milliseconds(2))
        }
        for _ in 0..<5 { rig.audio.deliver(ms: 100, level: -20) }
        rig.wiring.handle(.listen(tsNs: 2, utteranceId: Self.utt, op: .end))
        for _ in 0..<500 where !rig.wiring.controller.isIdle { try? await Task.sleep(for: .milliseconds(2)) }
        sender.flush()
        let types = sent.all.map(\.body.type)
        #expect(types.first == .audioBegin && types.last == .audioEnd)
        #expect(types.contains(.audioFrame))
    }

    // --- security pass 2026-12-25 ---

    @Test func anAbortPurgesEveryQueuedItemOfThatUtterance() async {  // H1
        let sent = VoiceWiringTests.Sent()
        let gate = Gate()
        gate.backlog = CloudAudioSender.maxBacklogBytes + 1  // nothing drains yet
        let sender = Self.sender(sent, gate: gate)
        sender.accept(.begin(utteranceId: Self.utt))
        for seq in 0..<20 { sender.accept(Self.frame(seq)) }
        sender.accept(.abort(utteranceId: Self.utt))
        #expect(sender.waiting == 0)
        gate.backlog = 0
        try? await Task.sleep(for: .milliseconds(60))
        sender.flush()
        #expect(sent.all.isEmpty)
    }

    @Test func aCancelledStreamedUtteranceSendsNoEnd() async {  // H1, through the wiring
        let rig = VoiceWiringTests.Rig()
        let sent = VoiceWiringTests.Sent()
        let gate = Gate()
        gate.backlog = CloudAudioSender.maxBacklogBytes + 1  // frames stay queued
        let sender = Self.sender(sent, gate: gate)
        rig.wiring.enableCloud(sender)
        rig.wiring.handle(.listen(tsNs: 1, utteranceId: Self.utt, op: .start, stream: true))
        for _ in 0..<500 where !rig.sent.statuses.contains(where: { $0.1 == .listening }) {
            try? await Task.sleep(for: .milliseconds(2))
        }
        for _ in 0..<5 { rig.audio.deliver(ms: 100, level: -20) }
        rig.wiring.handle(.listen(tsNs: 2, utteranceId: Self.utt, op: .cancel))
        for _ in 0..<500 where !rig.wiring.controller.isIdle { try? await Task.sleep(for: .milliseconds(2)) }
        gate.backlog = 0
        try? await Task.sleep(for: .milliseconds(60))
        sender.flush()
        #expect(sent.all.isEmpty)  // the queued begin and frames were purged; no end
    }

    @Test func aRevokedContactsGrantDropsTheNamesAtOnce() {
        let allowed = Gate()
        allowed.backlog = 1
        let source = KeytermSource(
            apps: { ["Notes"] }, names: { _ in ["Sam"] }, contactsAllowed: { allowed.backlog == 1 })
        _ = source.current()
        source.settle()
        #expect(source.current() == ["Housefly", "Notes", "Sam"])
        allowed.backlog = 0  // revoked: no wait for the 300 s refresh
        #expect(source.current() == ["Housefly", "Notes"])
    }
}
