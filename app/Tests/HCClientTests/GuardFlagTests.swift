import Darwin
import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCStop
import Testing

@testable import HCClient

/// F065 test step 4 through F033's `SessionGuard` rig (contract Rev 2 items 1 and 3): held keys first,
/// then one `false` per held app, then close and exit with F033's own codes.
@Suite(.serialized) struct GuardFlagTests {
    /// The rig's fake ledger plus a lease whose `false`s are written into the same book.
    static func rig() -> (GuardRig, LeaseRig) {
        let rig = GuardRig()
        let leases = LeaseRig()
        let book = rig.book
        leases.flags.onSet = { write in
            if !write.on { book.add("ax false \(write.pid)") }
        }
        for pid: Int32 in [501, 502] {
            #expect(leases.lease.acquire(LeaseRig.key(pid), agent: testAgent) == .held)
        }
        let lease = leases.lease
        rig.guardian.attach(afterRelease: { reason in lease.releaseAll(reason) })
        rig.holdCmdShift()
        return (rig, leases)
    }

    static let falses = ["ax false 501", "ax false 502"]

    @Test(arguments: GuardTests.PeerSide.allCases)
    func peerLostReleasesKeysThenFlagsThenExits0(_ side: GuardTests.PeerSide) async throws {
        let (rig, leases) = Self.rig()
        let (_, peer) = try await connectedBridge(rig)
        side.act(peer)
        #expect(rig.waitForExit())
        #expect(
            rig.afterDowns
                == GuardTests.ups + ["log hc-client: stopped: lost the brain connection"] + Self.falses + [
                    "close", "exit 0",
                ])
        #expect(leases.recorded.isEmpty)
        #expect(!FileManager.default.fileExists(atPath: leases.dir.file(leases.journal.name)))
        #expect(leases.flags.balanced)
    }

    @Test func aSignalReleasesKeysTellsThenFlagsThenExits143() {
        let (rig, leases) = Self.rig()
        rig.guardian.leave(ExitSignals.exitCode(SIGTERM), reason: .signal)
        #expect(
            rig.afterDowns
                == GuardTests.ups + ["log hc-client: stopped: signal", "tell signal"] + Self.falses + [
                    "close", "exit 143",
                ])
        #expect(leases.recorded.isEmpty)
        #expect(leases.flags.balanced)
    }

    @Test func aManualStopReleasesTheFlagsAndStaysUp() {
        let (rig, leases) = Self.rig()
        rig.guardian.stop(.manual)
        rig.guardian.queue.sync {}
        // F035: the guard's wire sources are the acknowledger's table, so a manual stop is told (`button`).
        #expect(rig.afterDowns == GuardTests.ups + ["log hc-client: stopped", "tell manual"] + Self.falses)
        #expect(leases.recorded.isEmpty)
        #expect(leases.flags.balanced)
    }

    /// Evaluator FAIL: a latch set outside the guard (the F031 tap's `.doubleEsc`) makes `stop` a no-op, so
    /// only `leave`'s own after-release step can send the `false`s.
    @Test func aLatchSetOutsideTheGuardStillReleasesTheFlagsOnLeave() {
        let (rig, leases) = Self.rig()
        #expect(rig.latch.trigger(reason: .doubleEsc))
        rig.guardian.leave(0)
        #expect(rig.afterDowns == GuardTests.ups + Self.falses + ["close", "exit 0"])
        #expect(leases.flags.falses(501) == 1 && leases.flags.falses(502) == 1)
        #expect(leases.recorded.isEmpty)
        #expect(leases.flags.balanced)
    }

    @Test func aLeaveAfterAStopStillSendsOneFalsePerApp() {
        let (rig, leases) = Self.rig()
        rig.guardian.stop(.manual)
        rig.guardian.leave(0)
        #expect(leases.flags.falses(501) == 1 && leases.flags.falses(502) == 1)
        #expect(rig.book.values.last == "exit 0")
    }
}
