import Dispatch
import Foundation
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// vision-p2 (M7, ADR 0076): a `task_cancel` that arrives while a computer-use `input` is queued or running on
/// the CU queue is never overtaken: the fence goes up at once (so the input stops at its next effect), and the
/// release and the ack wait until the CU queue's earlier work is done.
struct CuCancelOrderTests {
    @Test func theCancelWaitsForTheInputInFlightOnTheCuQueue() throws {
        let rig = CuRig()
        let fence = TaskFence()
        let cuQueue = DispatchQueue(label: "test.cu")
        let actQueue = DispatchQueue(label: "test.act")
        let bringQueue = DispatchQueue(label: "test.bring")
        let gate = DispatchSemaphore(value: 0)
        let acked = DispatchSemaphore(value: 0)
        let sawFence = Box(false)
        let ledger = rig.ledger
        cuQueue.async {  // an input in flight: it holds a key, then (fenced) lets it go at its next effect
            _ = ledger.down(.key(0), pid: CuRig.pid, agent: "agt_cli")
            gate.wait()
            sawFence.update { $0 = fence.refuses(agent: "agt_cli", seq: 1) }
            _ = ledger.up(.key(0), pid: CuRig.pid, agent: "agt_cli")
        }
        let handler = TaskCancelHandler(
            fence: fence, actQueue: actQueue, ledger: ledger, bringQueue: bringQueue, cuQueue: cuQueue,
            cancelHold: { _, _ in .none }, stopAll: {},
            send: { _ in
                acked.signal()
                return true
            }, log: { _ in })
        handler.handle(
            HCMessage(
                id: "msg_cancel1aaaaaa", agent: "agt_cli", tsNs: 1,
                body: .taskCancel(TaskCancelBody(taskSeq: 1))))
        #expect(fence.refuses(agent: "agt_cli", seq: 1))  // raised at once, on receipt
        #expect(acked.wait(timeout: .now() + 0.2) == .timedOut)  // not before the input in flight ended
        gate.signal()
        #expect(acked.wait(timeout: .now() + 2) == .success)
        #expect(sawFence.get && ledger.held.isEmpty)
    }
}
