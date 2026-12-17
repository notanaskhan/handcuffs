import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCReach
import Synchronization
import Testing

/// F053 (contract docs/sprints/F053.md Rev 3 §§ 3.1–3.3): the process's one hold. Stored only while Live with
/// the accepted arm id; taken once by whichever release path comes first; moved-away is sticky.
@Suite struct HoldSlotTests {
    private func live() -> (HoldSlot, LiveArming) {
        let arming = LiveArming()
        let tag = ArmTag()
        _ = tag.setOnce(bfArmID)
        _ = arming.tryArm()
        return (HoldSlot(isLive: { arming.isLive }, armTag: tag), arming)
    }

    @Test func storeNeedsLiveAndTheAcceptedArmId() {
        let (slot, arming) = live()
        #expect(!slot.store(heldRecord(), armID: "msg_otherarm00001"))
        #expect(slot.store(heldRecord(), armID: bfArmID))
        #expect(slot.isHolding)
        let (ended, endArming) = live()
        endArming.end()
        #expect(!ended.store(heldRecord(), armID: bfArmID) && !ended.isHolding)
        _ = arming
    }

    @Test func secondBringIsBusy() {
        let (slot, _) = live()
        #expect(slot.store(heldRecord(action: "act_1"), armID: bfArmID))
        #expect(!slot.store(heldRecord(action: "act_2"), armID: bfArmID))
        #expect(slot.take()?.record.actionID == "act_1")
    }

    @Test func takeIsOnceAndMatchesAgentAndAction() {
        let (slot, _) = live()
        #expect(slot.store(heldRecord(agent: "agt_main", action: "act_1"), armID: bfArmID))
        #expect(slot.take(agent: "agt_other", actionID: "act_1") == nil)
        #expect(slot.take(agent: "agt_main", actionID: "act_2") == nil)
        #expect(slot.isHolding)
        #expect(slot.take(agent: "agt_main", actionID: "act_1") != nil)
        #expect(slot.take() == nil && !slot.isHolding)
    }

    @Test func movedAwayIsStickyAndUnknownNeverCounts() {
        let (slot, _) = live()
        slot.noteFront(300)  // no hold yet: nothing to mark
        #expect(slot.store(heldRecord(), armID: bfArmID))
        slot.noteFront(nil)
        slot.noteFront(501)  // the held target itself
        #expect(!slot.movedAway)
        slot.noteFront(300)
        slot.noteFront(501)
        #expect(slot.movedAway)
        #expect(slot.take()?.movedAway == true)
    }

    @Test func abortVsReleaseOneActivation() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        let group = DispatchGroup()
        let results = Mutex<[ReleaseResult]>([])
        // Its own concurrent queue (the global pool can be saturated by the parallel suite) and a wide bound.
        let racers = DispatchQueue(label: "test.hold.race", attributes: .concurrent)
        for index in 0..<8 {
            racers.async(group: group) {
                let result =
                    index.isMultiple(of: 2)
                    ? rig.service.releaseHold()
                    : rig.service.releaseHold(agent: "agt_main", actionID: "act_1")
                results.withLock { $0.append(result) }
            }
        }
        racers.async(group: group) { rig.service.abort() }
        #expect(group.wait(timeout: .now() + 30) == .success)
        #expect(rig.runner.releases.count == 1)
        #expect(results.withLock { $0.filter { $0 != .none }.count } <= 1)
    }

    @Test func bringBackVsDisarmedOneActivation() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        rig.arming.end()  // disarm: the after-disarm step and a late bring_back race for the hold
        let first = rig.service.releaseHold(agent: "agt_main", actionID: "act_1")
        rig.service.abort()
        #expect(first == .restored(returnUs: 40_000))
        #expect(rig.runner.releases.count == 1)
    }

    @Test func releaseDuringBringStepIsNone() throws {
        let runner = FakeRunner.holding()
        let rig = BringRig(runner: runner)
        let during = Mutex<ReleaseResult?>(nil)
        runner.duringRun = { during.withLock { $0 = rig.service.releaseHold() } }
        #expect(rig.reply(try bringMessage())?.status == .ok)
        #expect(during.withLock { $0 } == ReleaseResult.none)  // nothing stored yet while the step runs
        #expect(rig.hold.isHolding)
    }

    @Test func storeAfterLiveEndedRestoresAtOnce() throws {
        let runner = FakeRunner.holding()
        let rig = BringRig(runner: runner)
        runner.duringRun = {
            _ = rig.latch.trigger(reason: .doubleEsc)
            rig.arming.end()
        }
        let body = try #require(rig.reply(try bringMessage()))
        #expect(body.status == .refused && body.reason == .stopped)
        #expect(runner.releases.count == 1 && !rig.hold.isHolding)
    }

    @Test func releaseTakesTheRestoreLeaseAndNeverWaitsForIt() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        #expect(rig.lease.tryTake(.act))  // a stop path never waits for an act's lease
        #expect(rig.service.releaseHold() == .restored(returnUs: 40_000))
        #expect(rig.lease.holder == .act)
    }

    @Test func movedAwayReachesTheRestoreStep() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        rig.hold.noteTakeover()
        _ = rig.service.releaseHold()
        #expect(rig.runner.releases.first?.movedAway == true)
    }
}
