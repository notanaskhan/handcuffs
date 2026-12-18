import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCReach
import Testing

/// F053 (contract docs/sprints/F053.md Rev 1 § 2.2, Rev 3 §§ 3.3–3.4): one focus lease per process. An act
/// holds it from ladder row 7 through its executor; the bring and restore steps hold it while they run; the
/// hold between them never does. Row 7b refuses every act once the hold was moved away from.
@Suite struct FocusLeaseTests {
    /// A hold whose target is the rig's frontmost app (pid 100), as after a bring-forward of that app.
    private func held(_ rig: ActRig) -> HoldSlot {
        let arming = rig.arming
        let slot = HoldSlot(isLive: { arming.isLive }, armTag: rig.armTag)
        var record = heldRecord()
        record.target.pid = ActRig.otherPid
        #expect(slot.store(record, armID: ActRig.armID))
        return slot
    }

    @Test func takeAndRelease() {
        let lease = FocusLease()
        #expect(lease.tryTake(.act))
        #expect(!lease.tryTake(.bringForward) && !lease.tryTake(.restore))
        lease.release(.bringForward)  // not the holder: no effect
        #expect(lease.holder == .act)
        lease.release(.act)
        #expect(lease.holder == nil && lease.tryTake(.restore))
    }

    @Test func actRefusedBusyWhileBringForwardHoldsLease() throws {
        let rig = ActRig()
        let lease = FocusLease()
        rig.lease = lease
        #expect(lease.tryTake(.bringForward))
        #expect(rig.refused(try rig.act()) == .busy)
        #expect(rig.sink.attempts == 0)
        lease.release(.bringForward)
        #expect(rig.answer(try rig.act(id: "act_rig000002")).status == .verified)
    }

    @Test func actRefusedBusyDuringARestoreStep() throws {
        let rig = ActRig()
        let lease = FocusLease()
        rig.lease = lease
        #expect(lease.tryTake(.restore))
        #expect(rig.refused(try rig.act()) == .busy)
    }

    @Test func bringForwardRefusedBusyWhileActInFlight() throws {
        let act = ActRig()
        let lease = FocusLease()
        act.lease = lease
        let message = try act.act()
        guard case .passed = act.checks.run(message, act.body(message)) else {
            Issue.record("the act did not pass the ladder")
            return
        }
        #expect(lease.holder == .act)  // in flight: the executor hasn't returned
        let bring = BringRig(lease: lease)
        #expect(bring.reply(try bringMessage()) == refusedBody(.busy))
        #expect(bring.runner.requests.isEmpty)
    }

    @Test func actPathGivesTheLeaseBackAfterTheExecutor() throws {
        let rig = ActRig()
        let lease = FocusLease()
        rig.lease = lease
        let path = ActPath(
            queue: DispatchQueue(label: "test.act"), checks: rig.checks, executor: rig.executor,
            sleepGap: rig.sleepGap, armTag: rig.armTag, onSleep: {})
        let message = try rig.act()
        #expect(path.answer(message, rig.body(message)).status == .verified)
        #expect(lease.holder == nil)
        let refusedLater = try rig.act()  // a replay: refused before row 7, the lease is never taken
        #expect(path.answer(refusedLater, rig.body(refusedLater)).reason == .replayed)
        #expect(lease.holder == nil)
    }

    @Test func actsNotBusyDuringHold() throws {
        let rig = ActRig()
        rig.lease = FocusLease()
        rig.hold = held(rig)
        #expect(rig.answer(try rig.act()).status == .verified)
    }

    @Test func aSwitchAwayDuringTheHoldMarksItAndRefusesEveryLaterAct() throws {
        let rig = ActRig()
        let slot = held(rig)
        rig.hold = slot
        rig.fake.frontmost = 300  // the user switched to another app
        #expect(rig.refused(try rig.act(id: "act_rig000001")) == .focusChanged)
        #expect(slot.movedAway)
        rig.fake.frontmost = ActRig.otherPid  // and came back: still moved away (sticky)
        #expect(rig.refused(try rig.act(id: "act_rig000002")) == .focusChanged)
        #expect(rig.sink.attempts == 0)
    }

    @Test func aTakeoverRefusesTheNextAct() throws {
        let rig = ActRig()
        let slot = held(rig)
        rig.hold = slot
        slot.noteTakeover()
        #expect(rig.refused(try rig.act()) == .focusChanged)
        #expect(rig.sink.attempts == 0)
    }
}
