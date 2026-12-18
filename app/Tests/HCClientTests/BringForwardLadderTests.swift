import Foundation
import HCClient
import HCProtocol
import HCReach
import HCStop
import Testing

/// F053 (contract docs/sprints/F053.md Rev 1 § 2.1 with Rev 3): the `bring_forward` ladder. First failure wins;
/// nothing below a refusal runs, and the engine never runs on a refusal.
@Suite struct BringForwardLadderTests {
    @Test func sleptRefusesStoppedAndEndsLive() throws {
        let rig = BringRig()
        rig.slept = true
        rig.ticketOK = false  // row 1 wins over everything below it
        #expect(rig.reply(try bringMessage()) == refusedBody(.stopped))
        #expect(rig.sleeps == 1 && !rig.arming.isLive)
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func stoppedComesFirst() throws {
        let rig = BringRig()
        _ = rig.latch.trigger(reason: .doubleEsc)
        rig.ticketOK = false
        #expect(rig.reply(try bringMessage()) == refusedBody(.stopped))
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func notArmedRefused() throws {
        let rig = BringRig(armed: false)
        rig.ticketOK = false
        #expect(rig.reply(try bringMessage()) == refusedBody(.notArmed))
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func badMacRefused() throws {
        let rig = BringRig()
        rig.ticketOK = false
        #expect(rig.reply(try bringMessage()) == refusedBody(.badTicket))
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func otherArmIdIsBadTicket() throws {
        let rig = BringRig()
        #expect(rig.reply(try bringMessage(armID: "msg_otherarm00001")) == refusedBody(.badTicket))
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func noArmTagIsBadTicket() throws {
        let rig = BringRig(armed: false)
        _ = rig.arming.tryArm()  // Live without an accepted arm id: never matches
        #expect(rig.reply(try bringMessage()) == refusedBody(.badTicket))
    }

    @Test func expiredIsRefused() throws {
        let rig = BringRig()
        #expect(rig.reply(try bringMessage(expires: bfNow - 1)) == refusedBody(.expired))
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func farFutureIsRefused() throws {
        let rig = BringRig()
        let ahead = bfNow + ActChecks.ttlNs + 1
        #expect(rig.reply(try bringMessage(expires: ahead)) == refusedBody(.expired))
    }

    @Test func boundaryNowEqualsExpiryPasses() throws {
        let rig = BringRig()
        #expect(rig.reply(try bringMessage(expires: bfNow))?.status == .ok)
        let edge = BringRig()
        #expect(edge.reply(try bringMessage(expires: bfNow + ActChecks.ttlNs))?.status == .ok)
    }

    @Test func replayedActionIdIsRefused() throws {
        let rig = BringRig()
        #expect(rig.reply(try bringMessage(action: "act_1"))?.status == .ok)
        #expect(rig.reply(try bringMessage(action: "act_1")) == refusedBody(.replayed))
        #expect(rig.runner.requests.count == 1)
    }

    @Test func actAndBringForwardWindowsAreSeparate() throws {
        // An act already used this id in the act path's own window: the bring-forward's window doesn't know it.
        let rig = BringRig()
        let actWindow = ReplayWindow()
        #expect(actWindow.record("act_1", expiresNs: bfNow + 1_000_000_000, now: bfNow) == .fresh)
        #expect(rig.reply(try bringMessage(action: "act_1"))?.status == .ok)
        #expect(rig.replay !== actWindow && rig.replay.count == 1 && actWindow.count == 1)
    }

    @Test func forgedTicketDoesNotBurnAnId() throws {
        let rig = BringRig()
        rig.ticketOK = false
        #expect(rig.reply(try bringMessage(action: "act_1")) == refusedBody(.badTicket))
        rig.ticketOK = true
        #expect(
            rig.reply(try bringMessage(action: "act_1", armID: "msg_otherarm00001"))
                == refusedBody(.badTicket))
        #expect(rig.reply(try bringMessage(action: "act_1", expires: bfNow - 1)) == refusedBody(.expired))
        #expect(rig.replay.count == 0)
        #expect(rig.reply(try bringMessage(action: "act_1"))?.status == .ok)
    }

    @Test func fullWindowIsBusy() throws {
        let rig = BringRig(replayCapacity: 1)
        #expect(rig.reply(try bringMessage(action: "act_1"))?.status == .ok)
        #expect(rig.reply(try bringMessage(action: "act_2")) == refusedBody(.busy, action: "act_2"))
    }

    @Test func privateModeOtherAppRefusesPrivateMode() throws {
        let rig = BringRig(privacy: [PrivateLatch.environmentKey: bfFixture])
        #expect(rig.reply(try bringMessage(bundle: bfNotes)) == refusedBody(.privateMode))
        #expect(rig.runner.requests.isEmpty)
        let same = BringRig(privacy: [PrivateLatch.environmentKey: bfFixture])
        let body = same.reply(try bringMessage(bundle: bfFixture))
        #expect(body?.status == .ok && body?.homeBundleId == nil)  // the user's other app isn't reported
    }

    @Test func privateModeInvalidRefuses() throws {
        let rig = BringRig(privacy: [PrivateLatch.environmentKey: "bad id!"])
        #expect(rig.reply(try bringMessage()) == refusedBody(.privateMode))
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func secureInputRefusesBeforeEngine() throws {
        let rig = BringRig()
        rig.secure = true
        #expect(rig.reply(try bringMessage()) == refusedBody(.secureField))
        #expect(rig.runner.requests.isEmpty)
    }

    @Test func aSecondBringWhileHeldIsBusy() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage(action: "act_1"))?.status == .ok)
        #expect(rig.reply(try bringMessage(action: "act_2")) == refusedBody(.busy, action: "act_2"))
        #expect(rig.runner.requests.count == 1)
    }

    @Test func aHeldBringIsStoredWithItsArmId() throws {
        let rig = BringRig(runner: .holding())
        let body = rig.reply(try bringMessage())
        #expect(body?.status == .ok && body?.returnUs == 0)
        let entry = try #require(rig.hold.take())
        #expect(entry.record == heldRecord() && entry.armID == bfArmID && !entry.movedAway)
    }

    @Test func storeAfterLiveEndedRestoresAtOnce() throws {
        let runner = FakeRunner.holding()
        let rig = BringRig(runner: runner)
        runner.duringRun = { rig.arming.end() }  // a disarm or stop ended Live during the bring step
        let body = try #require(rig.reply(try bringMessage()))
        #expect(body.status == .refused && body.reason == .notArmed)
        #expect(body.returnUs == 40_000)
        #expect(runner.releases.count == 1 && !rig.hold.isHolding)
    }

    @Test func stopBetweenChecksWins() throws {
        // A stop that lands while the ladder reads Secure Event Input (an OS read) wins at row 12.
        let rig = BringRig()
        let latch = rig.latch
        rig.onSecureRead = { _ = latch.trigger(reason: .doubleEsc) }
        #expect(rig.reply(try bringMessage()) == refusedBody(.stopped))
        #expect(rig.runner.requests.isEmpty)
        let disarmed = BringRig()
        let arming = disarmed.arming
        disarmed.onSecureRead = { arming.end() }
        #expect(disarmed.reply(try bringMessage()) == refusedBody(.notArmed))
        #expect(disarmed.runner.requests.isEmpty)
    }

    @Test func theLeaseIsHeldThroughTheBringStepAndGivenBack() throws {
        let runner = FakeRunner()
        let rig = BringRig(runner: runner)
        var seen: FocusLease.Holder?
        runner.duringRun = { seen = rig.lease.holder }
        #expect(rig.reply(try bringMessage())?.status == .ok)
        #expect(seen == .bringForward)
        #expect(rig.lease.holder == nil)
    }

    @Test func leaseReleasedAfterPrivateModeRefusal() throws {
        let rig = BringRig(privacy: [PrivateLatch.environmentKey: bfFixture])
        #expect(rig.reply(try bringMessage(bundle: bfNotes)) == refusedBody(.privateMode))
        #expect(rig.lease.holder == nil)
        #expect(rig.lease.tryTake(.act))
    }
}
