import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCReach
import Testing

/// F185 (ADR 0051; contract Rev 2 R2/R3/R12, Rev 2.1 R2.1-3): `task_cancel` and the bring-forward handler. The
/// engine is the scripted `FakeRunner`; the fence, hold slot, lease and handler are real. The engine-level proof
/// that a bring step ends at its next poll is `HCReachTests.BringForwardCancelTests`.
@Suite struct TaskCancelBringTests {
    typealias Rig = CancelRig

    static func holding() -> FakeRunner { FakeRunner.holding(agent: Rig.agent) }

    static func bring(_ seq: Int64 = 1, action: String = "act_1") throws -> HCMessage {
        try bringMessage(action: action, agent: Rig.agent, taskSeq: seq)
    }

    @Test func bringForwardAfterTheCancelIsRefused() throws {
        let rig = Rig()
        rig.deliver(1)
        _ = try rig.nextAck()
        #expect(rig.bring.reply(try Self.bring()) == refusedBody(.replaced))
        #expect(rig.bring.runner.requests.isEmpty)
    }

    @Test func holdSetBeforeTheCancelIsReleased() throws {
        let rig = Rig(runner: Self.holding())
        #expect(rig.bring.reply(try Self.bring())?.status == .ok)
        #expect(rig.bring.hold.isHolding)
        rig.deliver(1)
        let ack = try rig.nextAck()
        #expect(ack.hold == .restored)
        #expect(!rig.bring.hold.isHolding)
        #expect(rig.bring.runner.releases.count == 1)
        #expect(rig.bring.runner.aborts == 0)  // never abort() on a cancel
    }

    @Test func bringInFlightAtTheCancelNeverHolds() throws {
        let rig = Rig(runner: Self.holding())
        rig.bring.runner.duringRun = { rig.deliver(1) }  // the cancel lands while the bring step runs
        rig.bring.service.handle(try Self.bring())
        let ack = try rig.nextAck()
        #expect(rig.order == ["bring_forward_done", "task_cancelled"])  // the reply first, then the ack
        guard case .bringForwardDone(let done) = rig.outbox.messages.first?.body else {
            Issue.record("no bring_forward_done")
            return
        }
        #expect(done.status == .refused && done.reason == .replaced)
        #expect(done.returnUs == 40_000)  // the made hold was restored at once
        #expect(!rig.bring.hold.isHolding)  // never stored
        #expect(rig.bring.runner.releases.map(\.movedAway) == [false])
        #expect(ack.hold == .none)  // nothing left to release by then
        #expect(rig.bring.runner.cancelled?() == true)  // the engine's per-request stop reads the fence
        #expect(rig.bring.runner.aborts == 0)
    }

    /// fix-f053-activation C0 on the F185 path: a cancelled run whose accepted activation never landed (macOS
    /// dropped it, nothing restored) is no focus change, so `replaced` carries a null `return_us` too.
    @Test func replacedBringThatNeverLandedIsNoFocusChange() throws {
        let runner = FakeRunner(outcome: .timedOut) {
            $0.targetFrontUs = nil
            $0.reachUs = nil
            $0.returnUs = 0
        }
        let rig = Rig(runner: runner)
        rig.bring.runner.duringRun = { rig.deliver(1) }
        rig.bring.service.handle(try Self.bring())
        _ = try rig.nextAck()
        guard case .bringForwardDone(let done) = rig.outbox.messages.first?.body else {
            Issue.record("no bring_forward_done")
            return
        }
        #expect(done.status == .refused && done.reason == .replaced)
        #expect(done.returnUs == nil)
        #expect(rig.bring.runner.releases.isEmpty)
    }

    /// The same path when the target did come to the front first: that is a focus change (return_us non-null).
    @Test func replacedBringThatLandedIsAFocusChange() throws {
        let runner = FakeRunner(outcome: .timedOut) {
            $0.targetFrontUs = 20_000
            $0.reachUs = nil
            $0.returnUs = 0
        }
        let rig = Rig(runner: runner)
        rig.bring.runner.duringRun = { rig.deliver(1) }
        rig.bring.service.handle(try Self.bring())
        _ = try rig.nextAck()
        guard case .bringForwardDone(let done) = rig.outbox.messages.first?.body else {
            Issue.record("no bring_forward_done")
            return
        }
        #expect(done.reason == .replaced && done.returnUs == 0)
    }

    @Test func bsBringForwardWorksAfterACancel() throws {
        let rig = Rig(runner: Self.holding())
        #expect(rig.bring.reply(try Self.bring())?.status == .ok)
        rig.deliver(1)
        #expect(try rig.nextAck().hold == .restored)
        let next = rig.bring.reply(try Self.bring(2, action: "act_2"))
        #expect(next?.status == .ok)
        #expect(rig.bring.hold.isHolding)
        #expect(rig.bring.runner.cancelled?() == false)
        #expect(rig.bring.runner.aborts == 0)
    }

    @Test func replaceGestureInputIsForgiven() throws {
        let rig = Rig(runner: Self.holding())
        _ = rig.bring.reply(try Self.bring())
        rig.bring.hold.noteTakeover(atNs: 9_000_000_000)  // typing in the bar, 1 s before the cancel
        rig.nowNs.update { $0 = 10_000_000_000 }
        rig.deliver(1)
        #expect(try rig.nextAck().hold == .restored)
        #expect(rig.bring.runner.releases.map(\.movedAway) == [false])
    }

    @Test func oldInputIsATakeover() throws {
        let runner = Self.holding()
        runner.releaseResult = .leftAlone(.userMoved)
        let rig = Rig(runner: runner)
        _ = rig.bring.reply(try Self.bring())
        rig.bring.hold.noteTakeover(atNs: 6_000_000_000)  // 4 s before the cancel: past the grace
        rig.nowNs.update { $0 = 10_000_000_000 }
        rig.deliver(1)
        #expect(try rig.nextAck().hold == .leftAlone)
        #expect(rig.bring.runner.releases.map(\.movedAway) == [true])
    }

    @Test func frontSwitchIsNeverForgiven() throws {
        let rig = Rig(runner: Self.holding())
        _ = rig.bring.reply(try Self.bring())
        rig.bring.hold.noteFront(300)  // another app came to the front
        rig.deliver(1)
        _ = try rig.nextAck()
        #expect(rig.bring.runner.releases.map(\.movedAway) == [true])
    }

    @Test func anotherAgentsHoldIsLeftAlone() throws {
        let rig = Rig(runner: FakeRunner.holding(agent: "agt_other"))
        _ = rig.bring.reply(try bringMessage(agent: "agt_other"))
        rig.deliver(1)
        #expect(try rig.nextAck().hold == .none)
        #expect(rig.bring.hold.isHolding)
    }
}
