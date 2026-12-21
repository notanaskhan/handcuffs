import Dispatch
import Foundation
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// F185 (ADR 0051; contract docs/sprints/F185.md § 5.1 row 2, Rev 2.1): the client's `task_cancel` on the act
/// path. Fakes only: FakeWorld, FakeEventSink, a real ledger, fence, handler and queues.
@Suite struct TaskCancelTests {
    typealias Rig = CancelRig

    @Test func heldComboIsReleasedBeforeTheAck() throws {
        let rig = Rig()
        rig.act.between = { step in if step == 1 { rig.deliver(1) } }  // the cancel lands with cmd held
        let outcome = rig.answer(try rig.act(seq: 1))
        #expect(outcome.status == .refused && outcome.reason == .replaced)
        let events = rig.act.sink.events  // cmd down, then (the fence seen before shift) cmd up: nothing else
        #expect(events.map(\.input) == [.modifier(.command), .modifier(.command)])
        #expect(events.map(\.down) == [true, false])
        let ack = try rig.nextAck()
        #expect(ack.taskSeq == 1 && ack.failed == 0 && ack.hold == .none)
        #expect(rig.heldAtAck.get.first == [])  // the ups went out before the ack
        #expect(rig.act.ledger.held.isEmpty)
        #expect(rig.act.arming.isLive && !rig.act.latch.isStopped)  // a cancel is not a stop
    }

    @Test func aHeldEntryOfTheAgentIsReleasedByTheCancelItself() throws {
        let rig = Rig()
        #expect(rig.act.ledger.down(.key(12), pid: ActRig.pid, agent: Rig.agent) == .posted)
        rig.deliver(1)
        let ack = try rig.nextAck()
        #expect(ack.released == 1 && ack.failed == 0)
        #expect(rig.heldAtAck.get.first == [])
        #expect(rig.act.sink.events.last.map { !$0.down } == true)
        // Not sealed: the next task's act posts.
        let next = rig.answer(try rig.act(seq: 2, id: "act_rig000002"))
        #expect(next.status == .verified)
    }

    @Test func actAfterTheCancelIsRefusedWithZeroPosts() throws {
        let rig = Rig()
        rig.deliver(1)
        _ = try rig.nextAck()
        let outcome = rig.answer(try rig.act(seq: 1))
        #expect(outcome.status == .refused && outcome.reason == .replaced)
        #expect(rig.act.sink.events.isEmpty)
    }

    @Test func actQueuedBehindTheRunningOneIsRefused() throws {
        let rig = Rig()
        let gate = QueueGate()
        gate.park(rig.actQueue)  // an act is running
        rig.answerLater(try rig.act(seq: 1))  // received before the cancel, queued behind it
        rig.deliver(1)
        gate.release()
        let ack = try rig.nextAck()
        #expect(ack.taskSeq == 1)
        #expect(rig.order == ["act_result", "task_cancelled"])  // the reply first, then the ack
        guard case .actResult(let result) = rig.outbox.messages.first?.body else {
            Issue.record("no act_result")
            return
        }
        #expect(result.status == .refused && result.reason == .replaced)
        #expect(rig.act.sink.events.isEmpty)
    }

    @Test func replayedActIsRefusedReplaced() throws {
        let rig = Rig()
        let act = try rig.act(seq: 1)
        #expect(rig.answer(act).status == .verified)
        let posts = rig.act.sink.events.count
        rig.deliver(1)
        _ = try rig.nextAck()
        let again = rig.answer(act)
        #expect(again.status == .refused && again.reason == .replaced)  // the fence row comes before replay
        #expect(rig.act.sink.events.count == posts)
    }

    @Test func aFencedActNeverBurnsItsReplayID() throws {
        let rig = Rig()
        rig.deliver(1)
        _ = try rig.nextAck()
        _ = rig.answer(try rig.act(seq: 1, id: "act_rig000009"))
        #expect(rig.act.replay.count == 0)
    }

    @Test func otherAgentsEntriesAreUntouched() throws {
        let rig = Rig()
        #expect(rig.act.ledger.down(.modifier(.shift), pid: ActRig.pid, agent: "agt_other") == .posted)
        rig.deliver(1)
        let ack = try rig.nextAck()
        #expect(ack.released == 0)
        #expect(rig.act.ledger.held.map(\.agent) == ["agt_other"])
        #expect(!rig.fence.refuses(agent: "agt_other", seq: 1))
    }

    @Test func cancelFromSessionAgentIsIgnored() throws {
        let rig = Rig()
        rig.deliver(1, agent: HCMessage.sessionAgent)
        #expect(throws: CancelRig.RigError.self) { _ = try rig.nextAck() }
        #expect(rig.fence.level(agent: HCMessage.sessionAgent) == 0)
        #expect(rig.answer(try rig.act(seq: 1)).status == .verified)
    }

    @Test func lowerSeqCancelIsANoOpButAcked() throws {
        let rig = Rig()
        rig.deliver(3)
        _ = try rig.nextAck()
        #expect(rig.act.ledger.down(.key(4), pid: ActRig.pid, agent: Rig.agent) == .posted)
        for seq: Int64 in [2, 3] {
            rig.deliver(seq)
            let ack = try rig.nextAck()
            #expect(ack.taskSeq == seq && ack.released == 0 && ack.failed == 0 && ack.hold == .none)
        }
        #expect(rig.act.ledger.held.count == 1)  // nothing released by the no-op cancels
        #expect(rig.fence.level(agent: Rig.agent) == 3)
        #expect(rig.answer(try rig.act(seq: 3)).reason == .replaced)
        #expect(rig.answer(try rig.act(seq: 4, id: "act_rig000004")).status == .verified)
    }

    @Test func fenceSurvivesReArm() throws {
        let rig = Rig()
        rig.deliver(1)
        _ = try rig.nextAck()
        rig.act.arming.end()  // that Live period ends …
        let next = ActRig()  // … and a new one starts (fresh Live state and arm tag), same process fence
        next.fence = rig.fence
        let old = try rig.act(seq: 1)
        #expect(next.answer(old).reason == .replaced)
        #expect(next.answer(try rig.act(seq: 2, id: "act_rig000002")).status == .verified)
    }
}

@Suite struct TaskFenceTests {
    @Test func fenceIsPerAgent() {
        let fence = TaskFence()
        #expect(fence.raise(agent: "agt_a", seq: 2))
        #expect(fence.refuses(agent: "agt_a", seq: 1) && fence.refuses(agent: "agt_a", seq: 2))
        #expect(!fence.refuses(agent: "agt_a", seq: 3))
        #expect(!fence.refuses(agent: "agt_b", seq: 1))
    }

    @Test func fenceOnlyRises() {
        let fence = TaskFence()
        #expect(fence.raise(agent: "agt_a", seq: 5))
        #expect(!fence.raise(agent: "agt_a", seq: 5))
        #expect(!fence.raise(agent: "agt_a", seq: 4))
        #expect(fence.level(agent: "agt_a") == 5)
        #expect(fence.raise(agent: "agt_a", seq: 6))
    }

    @Test func agentsAreComparedByBytes() {
        let fence = TaskFence()
        fence.raise(agent: "agt_\u{00E9}", seq: 1)  // NFC
        #expect(!fence.refuses(agent: "agt_e\u{0301}", seq: 1))  // NFD: another agent
    }
}
