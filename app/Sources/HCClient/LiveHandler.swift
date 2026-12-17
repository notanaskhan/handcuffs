import Dispatch
import HCProtocol
import HCStop

/// F036 (docs/sprints/F036.md § 2.2, Rev 2): the client's answers to `arm`, `disarm` and `act`.
///
/// - `arm` → exactly one `arm_result` (reply_to = the arm's id). First hit wins: the latch is set →
///   `stopped`; not idle (already armed, or ended) → `unavailable`; Accessibility not trusted →
///   `not_trusted`; the stop tap isn't ok → `secure_input` / `stop_tap_unhealthy`; `tryArm()` lost →
///   `unavailable`; then, armed, the latch and the tap are checked again (a stop or a tap loss that landed
///   meanwhile ends it: `stopped` / the tap reason). A failed `armed` send ends Live and releases.
/// - `disarm` → Live ends and the ledger is released through `SessionGuard.disarmed` (no latch, no wire stop).
/// - `act` → exactly one `act_result`. F049: with an `ActPath`, the act goes to the act queue: sleep check,
///   the ordered last-line checks (`ActChecks`, stopped first), then the executor. Without one (F036 tests):
///   latch set → `refused/stopped`; not Live → `refused/not_armed`; else `failed/unsupported`. An act from
///   `agt_session` is dropped (acts are agent-scoped). The ticket is never logged.
/// - F049 (Rev 2 V12): `arm` sets the `ArmTag` once, after the pre-checks and before `tryArm()`, and marks
///   the sleep gap when armed.
///
/// Holds no event sink or ledger (guardrail G12); every release goes through `disarmed`. Runs on the bridge
/// callback queue; `armRefusal()` is called with no lock held here.
public final class LiveHandler: Sendable {
    private let latch: StopLatch
    private let arming: LiveArming
    private let armRefusal: @Sendable () -> StopTapRefusal?
    private let trusted: @Sendable () -> Bool
    private let send: @Sendable (HCMessage) -> Bool
    private let disarmed: @Sendable () -> Void
    private let log: @Sendable (String) -> Void
    private let clock: @Sendable () -> Int64
    private let acts: ActPath?

    public init(
        latch: StopLatch, arming: LiveArming, armRefusal: @escaping @Sendable () -> StopTapRefusal?,
        trusted: @escaping @Sendable () -> Bool, send: @escaping @Sendable (HCMessage) -> Bool,
        disarmed: @escaping @Sendable () -> Void, log: @escaping @Sendable (String) -> Void,
        clock: @escaping @Sendable () -> Int64 = { Int64(clamping: DispatchTime.now().uptimeNanoseconds) },
        acts: ActPath? = nil
    ) {
        self.latch = latch
        self.arming = arming
        self.armRefusal = armRefusal
        self.trusted = trusted
        self.send = send
        self.disarmed = disarmed
        self.log = log
        self.clock = clock
        self.acts = acts
    }

    public func handle(_ message: HCMessage) {
        // Security review LOW (as the brain's Router): `arm` and `disarm` count only from the session agent.
        let sessionLevel = message.agent == HCMessage.sessionAgent
        switch message.body {
        case .arm where !sessionLevel, .disarm where !sessionLevel: return
        case .arm: arm(message)
        case .act where sessionLevel && acts != nil: return
        case .disarm:
            arming.end()
            disarmed()
        case .act(let body): act(message, body)
        default: return
        }
    }

    /// F136 mapping over the tap refusal: Secure Event Input → `secure_input`; any other non-ok →
    /// `stop_tap_unhealthy`.
    public static func reason(for refusal: StopTapRefusal) -> ArmRefusalReason {
        refusal.cause == .secureInput ? .secureInput : .stopTapUnhealthy
    }

    private func arm(_ message: HCMessage) {
        let refusal = decide(armID: message.id)
        let reply = HCMessage.armResult(tsNs: clock(), replyTo: message.id, refusal: refusal)
        if !send(reply) {
            log(Self.notSentLine)
            if refusal == nil, arming.end() { disarmed() }
        }
    }

    /// Nil iff this call armed.
    private func decide(armID: String) -> ArmRefusalReason? {
        if latch.isStopped { return .stopped }
        if !arming.isIdle { return .unavailable }
        if !trusted() { return .notTrusted }
        if let refusal = armRefusal() { return Self.reason(for: refusal) }
        if let acts, !acts.armTag.setOnce(armID) { return .unavailable }
        guard arming.tryArm() else { return .unavailable }
        // Armed: a tap loss or a stop that landed since the checks above ends it now (Rev 2 item 8). The latch
        // is read last, after the second poll; a guard stop meanwhile has already ended `arming`.
        if let refusal = armRefusal() {
            arming.end()
            return Self.reason(for: refusal)
        }
        if latch.isStopped {
            arming.end()
            return .stopped
        }
        guard arming.isLive else { return .unavailable }
        acts?.sleepGap.mark()
        return nil
    }

    private func act(_ message: HCMessage, _ body: ActBody) {
        if let acts {
            acts.queue.async {
                let outcome = acts.answer(message, body)
                let reply = ActPath.reply(message, body, outcome, tsNs: self.clock())
                if !self.send(reply) { self.log(Self.notSentLine) }
            }
            return
        }
        let reply: HCMessage
        if latch.isStopped {
            reply = .actResult(
                tsNs: clock(), agent: message.agent, actionId: body.actionId, status: .refused,
                reason: .stopped)
        } else if !arming.isLive {
            reply = .actResult(
                tsNs: clock(), agent: message.agent, actionId: body.actionId, status: .refused,
                reason: .notArmed)
        } else {
            reply = .actResult(
                tsNs: clock(), agent: message.agent, actionId: body.actionId, status: .failed,
                reason: .unsupported)
        }
        if !send(reply) { log(Self.notSentLine) }
    }

    static let notSentLine = "hc-client: a reply to the brain could not be sent"
}
