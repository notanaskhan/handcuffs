import Dispatch
import HCProtocol

/// F049: one `act` from the bridge to its one `act_result`, on the act queue (ObserveService's queue, so
/// observes and acts never interleave; never the stop tap's thread). The Mac sleeping since arm ends Live
/// first (Rev 2 V4); then the ladder (`ActChecks`), then the executor. Exactly one reply per act, carrying
/// the act's own agent and action id; nothing from the app goes on the wire (`readback` stays null).
public struct ActPath: Sendable {
    public let queue: DispatchQueue
    let checks: ActChecks
    let executor: ActExecutor
    let sleepGap: SleepGap
    let armTag: ArmTag
    let onSleep: @Sendable () -> Void

    public init(
        queue: DispatchQueue, checks: ActChecks, executor: ActExecutor, sleepGap: SleepGap, armTag: ArmTag,
        onSleep: @escaping @Sendable () -> Void
    ) {
        self.queue = queue
        self.checks = checks
        self.executor = executor
        self.sleepGap = sleepGap
        self.armTag = armTag
        self.onSleep = onSleep
    }

    /// Rev 2 V4: every client heartbeat also reads the sleep gap; a Mac that slept since arm ends Live.
    public func heartbeat() {
        if sleepGap.slept() { onSleep() }
    }

    /// The reply body for one act. Call it on `queue`.
    public func answer(_ message: HCMessage, _ body: ActBody) -> ActExecutor.Outcome {
        if sleepGap.slept() {
            onSleep()
            return ActExecutor.Outcome(status: .refused, reason: .stopped)
        }
        defer { checks.lease?.release(.act) }  // F053: taken at row 7, held through the executor
        switch checks.run(message, body) {
        case .refused(let reason): return ActExecutor.Outcome(status: .refused, reason: reason)
        case .failed(let reason): return ActExecutor.Outcome(status: .failed, reason: reason)
        case .passed(let passed): return executor.execute(passed)
        }
    }

    public static func reply(
        _ message: HCMessage, _ body: ActBody, _ outcome: ActExecutor.Outcome, tsNs: Int64
    )
        -> HCMessage
    {
        let refused = outcome.status == .refused
        let reasonless = outcome.status == .verified || outcome.status == .unverifiable
        var range: InsertedRange?  // F062 (Rev 2 R10): an insert's proven range only, and only when verified
        if case .insert = body.args, outcome.status == .verified { range = outcome.range }
        return .actResult(
            tsNs: tsNs, agent: message.agent, actionId: body.actionId, status: outcome.status,
            reason: reasonless ? nil : outcome.reason, actUs: refused ? nil : outcome.actUs,
            verifyUs: refused ? nil : outcome.verifyUs, range: range, via: refused ? nil : outcome.via)
    }
}
