import Foundation
import HCBridge
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

/// F036 § 2.3 (Rev 2 item 7): every session end disarms; `disarmed()` releases the ledger without the latch;
/// a failed release is retried once more 50 ms later on the guard queue.
@Suite(.serialized) struct GuardLiveTests {
    static let peerLosses: [PeerLostReason] = [.eof, .heartbeatMissed]

    @Test(arguments: peerLosses) func peerLostEveryReasonDisarmsAndReleases(_ lost: PeerLostReason) {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.holdCmdShift()
        rig.onBridge { rig.guardian.peerLost(lost) }
        #expect(!rig.arming.isLive)
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.book.values.last == "exit 0")
    }

    @Test func leaveDisarms() {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.onBridge { rig.guardian.leave(0) }
        #expect(!rig.arming.isLive)
    }

    @Test func aDisarmReleasesHeldInputWithoutTheLatch() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.holdCmdShift()
        #expect(rig.dir.exists(LiveRig.fileName))  // journaled while Live
        let disarm = try rig.disarm(.user)
        rig.onBridge { rig.handler.handle(disarm) }
        #expect(!rig.arming.isLive && !rig.latch.isStopped)
        #expect(rig.ledger.held.isEmpty)  // mutant (h)
        #expect(rig.book.values.contains("up shift 4242 latched=false"))
        #expect(rig.book.values.contains("log " + SessionGuard.liveEndedLine))
        #expect(!rig.book.values.contains { $0.hasPrefix("tell") })  // no wire stop
        #expect(!rig.dir.exists(LiveRig.fileName))
        // Sealed: no down posts again in this process.
        #expect(rig.ledger.down(.modifier(.option), pid: 4242, agent: testAgent) != .posted)
    }

    @Test func failedUpRetried50msLater() {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.holdCmdShift()
        rig.sink.fail(.init(.modifier(.shift), down: false), times: 2)  // releaseAll tries twice
        rig.onBridge { rig.guardian.stop(.manual) }
        #expect(rig.ledger.held.map(\.input) == [.modifier(.shift)])
        #expect(rig.timers.delays == [SessionGuard.retryDelay])  // mutant 18
        rig.timers.fireAll()
        rig.guardian.queue.sync {}
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.book.count("log hc-client: stop: 1 held key") == 1)  // logged once, not again
    }

    @Test func theRetryDoesNothingOnceTheSessionExited() {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.holdCmdShift()
        rig.sink.fail(.init(.modifier(.shift), down: false), times: 99)
        rig.onBridge { rig.guardian.stop(.manual) }
        rig.onBridge { rig.guardian.leave(0) }
        let attempts = rig.sink.attempts
        rig.timers.fireAll()
        rig.guardian.queue.sync {}
        #expect(rig.sink.attempts == attempts)
    }

    /// Rev 2 item 7: `end()` runs before the release, so the journal (Live only) refuses the rewrite; the
    /// held-input file still lists the entry that failed to come up, and the delayed retry neither crashes
    /// nor loses it.
    @Test func endBeforeReleaseKeepsFailedEntry() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.holdCmdShift()
        rig.sink.fail(.init(.modifier(.shift), down: false), times: 99)
        let disarm = try rig.disarm(.user)
        rig.onBridge { rig.handler.handle(disarm) }
        #expect(rig.ledger.held.map(\.input) == [.modifier(.shift)])
        try Self.expectFileLists(.modifier(.shift), rig)
        rig.timers.fireAll()
        rig.guardian.queue.sync {}
        #expect(rig.ledger.held.map(\.input) == [.modifier(.shift)])  // still failing: kept
        try Self.expectFileLists(.modifier(.shift), rig)
    }

    @Test func endBeforeReleaseThenTheRetrySucceeds() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.holdCmdShift()
        rig.sink.fail(.init(.modifier(.shift), down: false), times: 2)
        let disarm = try rig.disarm(.user)
        rig.onBridge { rig.handler.handle(disarm) }
        try Self.expectFileLists(.modifier(.shift), rig)
        rig.timers.fireAll()
        rig.guardian.queue.sync {}
        #expect(rig.ledger.held.isEmpty)
        #expect(!rig.dir.exists(LiveRig.fileName))  // an empty rewrite is allowed while not Live
    }

    static func expectFileLists(_ input: HeldInput, _ rig: LiveRig) throws {
        guard case .file(let contents) = rig.store.read(LiveRig.fileName) else {
            Issue.record("the held-input file should still be there")
            return
        }
        #expect(contents.records.map(\.entry.input).contains(input))
    }
}
