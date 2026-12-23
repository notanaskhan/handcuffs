import Dispatch
import HCInput
import HCProtocol

/// F185 (ADR 0051; contract docs/sprints/F185.md § 0.2, Rev 2 R1/R2/R12, Rev 2.1): the client's answer to the
/// brain's `task_cancel` (a new task replaced the agent's running one). Not a stop: the latch, Live and the
/// ledger's seal are never touched.
///
/// In order:
/// 1. on receipt, synchronously on the bridge's callback queue, before anything is queued: the agent's task fence
///    goes up to `task_seq` (`TaskFence`). From here every act and bring-forward of that task is refused
///    `replaced`, an executing act stops at its next effect boundary and a bring step at its next poll;
/// 2. `async` on the act queue (the observe service's serial queue, shared with observes): so it runs after the
///    act in flight and after every observe received before the cancel (Rev 2.1 R2.1-2: no barrier needed);
///    the agent's held input is released without sealing (`HeldLedger.release(agent:)`, one retry inside). An up
///    that still failed stops the whole client (`stopAll`, the guard's `.error` stop): a stuck key never carries
///    over into the next task (Rev 2 R1, I16);
/// 3. `async` on the bring-forward queue (after any bring step in flight): the agent's stored hold is released
///    under the `bring_back` rules, the cancel's arrival being the stop instant (the replace gesture is forgiven,
///    Rev 2 R12). Never `abort()` (Rev 2.1 R2.1-3);
/// 4. one `task_cancelled{task_seq, released, failed, hold}` with the agent's id.
/// A cancel from `agt_session` is ignored (cancels are agent-scoped). A lower or equal `task_seq` (the fence didn't
/// move) releases nothing and is still acked (`released 0, failed 0, hold none`).
///
/// Guardrails G-R1/G-R7: this file posts nothing itself (its only ledger call is `release(agent:)`), never waits
/// on a queue synchronously, and never aborts the bring-forward engine.
public final class TaskCancelHandler: Sendable {
    private let fence: TaskFence
    private let actQueue: DispatchQueue
    private let ledger: HeldLedger
    private let bringQueue: DispatchQueue
    /// vision-p2 (M7): the computer-use queue. An `input` already queued or running there drains first (each
    /// re-reads the raised fence before every effect and stops), so the release runs after its last effect.
    private let cuQueue: DispatchQueue?
    private let cancelHold: @Sendable (String, UInt64) -> BringBackStatus
    private let stopAll: @Sendable () -> Void
    private let send: @Sendable (HCMessage) -> Bool
    private let log: @Sendable (String) -> Void
    private let uptimeNs: @Sendable () -> UInt64

    public init(
        fence: TaskFence, actQueue: DispatchQueue, ledger: HeldLedger, bringQueue: DispatchQueue,
        cuQueue: DispatchQueue? = nil,
        cancelHold: @escaping @Sendable (String, UInt64) -> BringBackStatus,
        stopAll: @escaping @Sendable () -> Void, send: @escaping @Sendable (HCMessage) -> Bool,
        log: @escaping @Sendable (String) -> Void,
        uptimeNs: @escaping @Sendable () -> UInt64 = { DispatchTime.now().uptimeNanoseconds }
    ) {
        self.fence = fence
        self.actQueue = actQueue
        self.ledger = ledger
        self.bringQueue = bringQueue
        self.cuQueue = cuQueue
        self.cancelHold = cancelHold
        self.stopAll = stopAll
        self.send = send
        self.log = log
        self.uptimeNs = uptimeNs
    }

    /// The bridge's `onMessage`: only an agent-scoped `task_cancel`; everything else is ignored.
    public func handle(_ message: HCMessage) {
        guard case .taskCancel(let body) = message.body, message.agent != HCMessage.sessionAgent else {
            return
        }
        let agent = message.agent
        let seq = body.taskSeq
        let arrived = uptimeNs()
        let moved = fence.raise(agent: agent, seq: seq)  // 1: before anything else is queued
        // M7 (vision-p2): with a computer-use queue, step 2 first lets every input queued there before this
        // cancel finish (each stops at its next effect, fenced), then joins the act queue.
        let enqueue: (@escaping @Sendable () -> Void) -> Void = { [actQueue, cuQueue] work in
            if let cuQueue {
                cuQueue.async { actQueue.async(execute: work) }
            } else {
                actQueue.async(execute: work)
            }
        }
        enqueue {
            let report = moved ? self.ledger.release(agent: agent) : nil  // 2
            let released = report?.released.count ?? 0
            let failed = report?.failed.count ?? 0
            if failed > 0 {
                self.log(StopRelease.failureLine(count: failed))
                self.stopAll()
            }
            self.bringQueue.async {
                let hold: BringBackStatus = moved ? self.cancelHold(agent, arrived) : .none  // 3
                let ack = TaskCancelledBody(taskSeq: seq, released: released, failed: failed, hold: hold)
                let tsNs = Int64(clamping: self.uptimeNs())
                self.log(Self.line)
                if !self.send(.taskCancelled(tsNs: tsNs, agent: agent, body: ack)) {  // 4
                    self.log(Self.notSentLine)
                }
            }
        }
    }

    /// One fixed line per cancel: no ids, no text.
    public static let line = "hc-client: task cancelled"
    public static let notSentLine = "hc-client: the task cancel could not be acknowledged"
}
