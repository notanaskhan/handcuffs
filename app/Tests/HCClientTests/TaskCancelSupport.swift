import Dispatch
import Foundation
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

/// F185 test rig: the act path (`ActRig`) and the bring-forward handler (`BringRig`) sharing one task fence, with a
/// real `TaskCancelHandler` on a serial act queue and the bring rig's queue, and a real `SessionGuard` as the
/// global stop (`stopAll`). Every reply (act results, bring replies, acks) lands in one ordered outbox.
final class CancelRig: @unchecked Sendable {
    static let agent = "agt_fixture"  // the `act--keys` fixture's agent
    let fence = TaskFence()
    let act = ActRig()
    let bring: BringRig
    let actQueue = DispatchQueue(label: "test.f185.act")
    /// The bring rig's outbox: bring replies, act replies (`answerLater`) and acks, in order.
    let outbox: BringOutbox
    let sessionGuard: SessionGuard
    let nowNs = Box<UInt64>(10_000_000_000)
    /// What the ledger held when each ack was sent (index-aligned with the acks).
    let heldAtAck = Box<[[HeldEntry]]>([])
    private(set) var handler: TaskCancelHandler!

    init(runner: FakeRunner = FakeRunner()) {
        act.fence = fence
        bring = BringRig(runner: runner, fence: fence)
        outbox = bring.outbox
        let act = act
        sessionGuard = SessionGuard(
            latch: act.latch, ledger: act.ledger, log: { _ in }, tell: { _ in }, exit: { _ in },
            pause: { _ in }, arming: act.arming)
        let outbox = outbox
        let held = heldAtAck
        let bring = bring
        let guardRef = sessionGuard
        let now = nowNs
        handler = TaskCancelHandler(
            fence: fence, actQueue: actQueue, ledger: act.ledger, bringQueue: bring.service.queue,
            cancelHold: { agent, atNs in bring.service.cancel(agent: agent, atNs: atNs) },
            stopAll: { guardRef.stop(.error) },
            send: { message in
                held.update { $0.append(act.ledger.held) }
                outbox.send(message)
                return true
            },
            log: { _ in }, uptimeNs: { now.get })
    }

    static func cancel(_ seq: Int64, agent: String = agent) -> HCMessage {
        HCMessage(
            id: "msg_cancel\(seq)aaaaaa", agent: agent, tsNs: 1,
            body: .taskCancel(TaskCancelBody(taskSeq: seq)))
    }

    func deliver(_ seq: Int64, agent: String = agent) { handler.handle(Self.cancel(seq, agent: agent)) }

    /// The next ack (waits up to 2 s for one more message in the outbox).
    func nextAck() throws -> TaskCancelledBody {
        let deadline = Date().addingTimeInterval(2)
        while Date() < deadline {
            if let ack = acks.dropFirst(seenAcks).first {
                seenAcks += 1
                return ack
            }
            _ = outbox.done.wait(timeout: .now() + 0.05)
        }
        throw RigError.noAck
    }

    private var seenAcks = 0

    var acks: [TaskCancelledBody] {
        outbox.messages.compactMap {
            if case .taskCancelled(let body) = $0.body { return body }
            return nil
        }
    }

    /// The order of message kinds in the outbox ("act_result", "bring_forward_done", "task_cancelled", ...).
    var order: [String] { outbox.messages.map(\.type.rawValue) }

    /// An act of task `seq` (the rig's keys act unless told otherwise), answered on the act queue like ActPath.
    func act(seq: Int64, id: String = "act_rig000001", args: ActArgs = .keys(combo: "cmd+shift+n")) throws
        -> HCMessage
    {
        var message = try act.act(args, id: id)
        guard case .act(var body) = message.body else { throw RigError.noAct }
        body.taskSeq = seq
        message.body = .act(body)
        return message
    }

    func answer(_ message: HCMessage) -> ActExecutor.Outcome {
        actQueue.sync { act.answer(message) }
    }

    /// Answers on the act queue and puts the reply in the outbox (as `LiveHandler` does), asynchronously.
    func answerLater(_ message: HCMessage) {
        actQueue.async { [self] in
            let outcome = act.answer(message)
            outbox.send(ActPath.reply(message, act.body(message), outcome, tsNs: 1))
        }
    }

    enum RigError: Error {
        case noAck
        case noAct
    }
}

/// A one-shot gate a queue can be parked on.
final class QueueGate: @unchecked Sendable {
    let open = DispatchSemaphore(value: 0)
    let parked = DispatchSemaphore(value: 0)

    /// Parks `queue` until `release()`; returns once it is parked.
    func park(_ queue: DispatchQueue) {
        queue.async { [self] in
            parked.signal()
            open.wait()
        }
        parked.wait()
    }

    func release() { open.signal() }
}
