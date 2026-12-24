import Foundation
import HCProtocol

/// integrations (ADR 0085, protocol v1.22): the `integration` member on the service's serial queue. `CuChecks`
/// first (stopped, Live, ticket, arm id, task fence, expiry, replay, Private mode, a private window in front,
/// the user's hands; the app is `integration.<capability>` with no pid), then `IntegrationTools`, which may
/// wait on the macOS permission prompt the first time and re-reads the latch, Live and the fence before any
/// change. No window opens and nothing is logged.
extension CuService {
    static let integrationRefused: Set<InputReason> = [
        .stale, .stopped, .notArmed, .replaced, .wrongApp, .notFound, .noAccess, .unsupported, .offLimits,
        .expired,
    ]

    func runIntegration(_ message: HCMessage, _ body: InputBody) {
        let start = world.nowNs()
        let passed: CuChecks.Passed
        switch checks.run(message, body) {
        case .failure(let why):
            return reply(
                message, .inputResult(.init(actionId: body.actionId, status: .refused, reason: why, ms: nil)))
        case .success(let got): passed = got
        }
        guard let tools = integrations, let args = body.args.integration else {
            return reply(message, .inputResult(Self.integrationResult(body, .failure(.unsupported), ms: nil)))
        }
        let checks = self.checks
        let agent = passed.agent
        let seq = body.taskSeq
        Task {
            let got = await tools.run(args) { checks.held(agent: agent, seq: seq, startedNs: start) }
            self.queue.async {
                self.reply(message, .inputResult(Self.integrationResult(body, got, ms: self.elapsed(start))))
            }
        }
    }

    static func integrationResult(_ body: InputBody, _ got: IntegrationTools.Outcome, ms: Int?)
        -> InputResultBody
    {
        switch got {
        case .success(let outcome):
            return InputResultBody(
                actionId: body.actionId, status: .done, reason: nil, ms: ms, integration: outcome)
        case .failure(let why):
            let refused = integrationRefused.contains(why)
            return InputResultBody(
                actionId: body.actionId, status: refused ? .refused : .failed, reason: why,
                ms: refused ? nil : ms)
        }
    }
}
