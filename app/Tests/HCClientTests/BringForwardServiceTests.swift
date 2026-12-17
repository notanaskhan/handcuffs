import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCReach
import Testing

/// F052: the client's `bring_forward` handler (contract "The handler", Rev 2 items 7 and optional). Fakes
/// only: the engine is a scripted runner; nothing is activated.
final class FakeRunner: BringForwardRunner, @unchecked Sendable {
    private let lock = NSLock()
    var report: BringForwardReport
    private(set) var requests: [BringForwardRequest] = []
    private(set) var aborts = 0
    var running = false

    init(outcome: BringForwardOutcome = .ok, span: ((inout BringForwardSpan) -> Void)? = nil) {
        var made = BringForwardSpan(agent: "agt_main", actionID: "act_1", targetBundleID: bfNotes)
        made.homeBundleID = "com.apple.Terminal"
        made.focusChange = true
        made.reachUs = 145_000
        made.returnUs = 65_000
        span?(&made)
        report = BringForwardReport(outcome: outcome, span: made)
    }

    func run(_ request: BringForwardRequest) -> BringForwardReport {
        lock.withLock { requests.append(request) }
        return report
    }

    func abort() { lock.withLock { aborts += 1 } }
    var inProgress: Bool { running }
}

let bfNotes = "com.apple.Notes"
let bfFixture = "dev.hcfixture.FixtureApp"

/// A `bring_forward` as the brain sends it (decoded from wire JSON, so it went through the schema).
func bringMessage(
    bundle: String = bfNotes, pid: Int? = 501, action: String = "act_1", agent: String = "agt_main",
    wait: Int = 300
) throws -> HCMessage {
    let pidText = pid.map(String.init) ?? "null"
    let json =
        "{\"agent\":\"\(agent)\",\"body\":{\"action_id\":\"\(action)\",\"app\":{\"bundle_id\":\"\(bundle)\","
        + "\"pid\":\(pidText)},\"decision_id\":\"dec_1\",\"ticket\":\"" + String(repeating: "ab", count: 32)
        + "\",\"arm_id\":\"msg_armarmarm0001\",\"expires_ns\":9000000000000000000"
        + ",\"wait_ms\":\(wait),\"hold\":true},\"id\":\"msg_0001bring\",\"ts_ns\":1,\"type\":\"bring_forward\",\"v\":1}"
    return try HCMessage.decode(line: Data(json.utf8))
}

final class BringOutbox: @unchecked Sendable {
    private let lock = NSLock()
    private var sent: [HCMessage] = []
    let done = DispatchSemaphore(value: 0)
    func send(_ message: HCMessage) {
        lock.withLock { sent.append(message) }
        done.signal()
    }
    var messages: [HCMessage] { lock.withLock { sent } }
}

struct BringRig {
    let runner: FakeRunner
    let mirror: PrivacyMirror
    let outbox = BringOutbox()
    let service: BringForwardService

    init(
        runner: FakeRunner = FakeRunner(), stopped: Bool = false, armed: Bool = true,
        ticket: RefusalReason? = nil,
        privacy: [String: String] = [:],
        own: OwnApps = OwnApps(pids: [999], bundleIDs: ["dev.handcuffs.client"])
    ) {
        self.runner = runner
        mirror = PrivacyMirror(PrivateLatch(environment: privacy))
        let outbox = self.outbox
        service = BringForwardService(
            runner: runner, isStopped: { stopped }, isArmed: { armed }, verify: { _ in ticket },
            privacy: mirror,
            own: own, send: { outbox.send($0) })
    }

    func reply(_ message: HCMessage) -> BringForwardDoneBody? {
        guard let out = service.queue.sync(execute: { service.reply(to: message) }),
            case .bringForwardDone(let body) = out.body
        else { return nil }
        return body
    }
}

extension HCClientTests {
    private func refusedBody(_ reason: RefusalReason) -> BringForwardDoneBody {
        BringForwardDoneBody(
            actionID: "act_1", status: .refused, reason: reason, homeBundleId: nil, reachUs: nil,
            returnUs: nil)
    }

    @Test func aGoodRequestRunsTheEngineWithTheAgentAndClaim() throws {
        let rig = BringRig()
        let body = rig.reply(try bringMessage(pid: 501, agent: "agt_main", wait: 1000))
        #expect(
            body
                == BringForwardDoneBody(
                    actionID: "act_1", status: .ok, reason: nil, homeBundleId: "com.apple.Terminal",
                    reachUs: 145_000,
                    returnUs: 65_000))
        #expect(
            rig.runner.requests == [
                BringForwardRequest(
                    agent: "agt_main", actionID: "act_1", bundleID: bfNotes, pid: 501, waitMs: 1000)
            ])
    }

    @Test func theReplyEchoesTheAgentAndIsValidOnTheWire() throws {
        for agent in ["agt_main", "agt_other"] {
            let rig = BringRig()
            let message = try bringMessage(agent: agent)
            let out = try #require(rig.service.queue.sync { rig.service.reply(to: message) })
            #expect(out.agent == agent)
            #expect(out.type == .bringForwardDone)
            let line = try out.encodeCanonical()
            #expect(try HCMessage.decode(line: line) == out)
        }
    }

    @Test func refusalsComeInOrderAndNeverRunTheEngine() throws {
        let cases: [(BringRig, RefusalReason)] = [
            (BringRig(stopped: true, armed: false, ticket: .badTicket), .stopped),
            (BringRig(armed: false, ticket: .badTicket), .notArmed),
            (BringRig(ticket: .badTicket), .badTicket),
        ]
        for (rig, reason) in cases {
            #expect(rig.reply(try bringMessage()) == refusedBody(reason))
            #expect(rig.runner.requests.isEmpty)
        }
    }

    @Test func aRepeatedActionIDIsStale() throws {
        let rig = BringRig()
        #expect(rig.reply(try bringMessage(action: "act_1"))?.status == .ok)
        #expect(rig.reply(try bringMessage(action: "act_1")) == refusedBody(.stale))
        #expect(rig.runner.requests.count == 1)
        for index in 2...257 { _ = rig.reply(try bringMessage(action: "act_\(index)")) }
        // Only the last 256 ids are kept: act_1 has been forgotten.
        #expect(rig.reply(try bringMessage(action: "act_1"))?.status == .ok)
    }

    @Test func privateModeRefusesEveryOtherApp() throws {
        let other = BringRig(privacy: [PrivateLatch.environmentKey: bfFixture])
        #expect(other.reply(try bringMessage(bundle: bfNotes)) == refusedBody(.wrongApp))
        #expect(
            other.reply(try bringMessage(bundle: "dev.hcfixture.fixtureapp", action: "act_2"))?.reason
                == .wrongApp)
        let invalid = BringRig(privacy: [PrivateLatch.environmentKey: "bad id!"])
        #expect(invalid.reply(try bringMessage()) == refusedBody(.wrongApp))
        #expect(other.runner.requests.isEmpty && invalid.runner.requests.isEmpty)
        // The private app itself runs, and the user's other apps aren't reported.
        let same = BringRig(privacy: [PrivateLatch.environmentKey: bfFixture])
        let body = same.reply(try bringMessage(bundle: bfFixture))
        #expect(body?.status == .ok && body?.homeBundleId == nil)
    }

    @Test func theMirrorFollowsALatchMadeLater() throws {
        let rig = BringRig()
        rig.mirror.update(.app(bfFixture))
        #expect(rig.reply(try bringMessage(bundle: bfNotes)) == refusedBody(.wrongApp))
    }

    @Test func ourOwnAppIsNeverBroughtForward() throws {
        let byPID = BringRig(own: OwnApps(pids: [501], bundleIDs: []))
        #expect(byPID.reply(try bringMessage(pid: 501)) == refusedBody(.wrongApp))
        let byBundle = BringRig()
        #expect(byBundle.reply(try bringMessage(bundle: "dev.handcuffs.client")) == refusedBody(.wrongApp))
        #expect(byPID.runner.requests.isEmpty && byBundle.runner.requests.isEmpty)
    }

    @Test func outcomesMapToTheWireDeterministically() {
        func body(_ outcome: BringForwardOutcome, _ edit: ((inout BringForwardSpan) -> Void)? = nil)
            -> BringForwardDoneBody
        {
            BringForwardService.done(
                FakeRunner(outcome: outcome, span: edit).report, actionID: "act_1", privacy: .off)
        }
        let ok = body(.ok)
        #expect(ok.status == .ok && ok.reason == nil && ok.reachUs == 145_000 && ok.returnUs == 65_000)
        let noop = body(.alreadyReachable) {
            $0.focusChange = false
            $0.reachUs = 0
            $0.returnUs = nil
        }
        #expect(noop.status == .ok && noop.reachUs == 0 && noop.returnUs == nil)
        let front = body(.timedOut) {
            $0.targetFrontUs = 20_000
            $0.reachUs = nil
        }
        #expect(front.status == .timeout && front.reason == nil && front.returnUs == 65_000)
        let never = body(.timedOut) {
            $0.targetFrontUs = nil
            $0.reachUs = nil
            $0.returnUs = 0
        }
        #expect(never.status == .failed && never.returnUs == 0)
        #expect(body(.refused(.stopped)).reason == .stopped)
        #expect(body(.refused(.userSwitched)) { $0.returnUs = 0 }.reason == .focusChanged)
        #expect(body(.refused(.ownApp)).reason == .wrongApp)
        for refusal: BringForwardRefusal in [
            .unreachable(.offSpace), .notRunning, .hidden, .notActivatable, .targetIsFrontmost, .notTrusted,
        ] {
            let mapped = body(.refused(refusal)) {
                $0.focusChange = false
                $0.returnUs = nil
                $0.reachUs = nil
            }
            #expect(mapped.status == .refused && mapped.reason == .unreachable && mapped.returnUs == nil)
        }
        #expect(body(.refused(.noHome)) { $0.focusChange = false }.status == .failed)
        for failure: BringForwardFailure in [.activationDenied, .targetQuit, .homeNotRestored] {
            #expect(body(.failed(failure)).status == .failed)
        }
        // Focus-change rule: return_us is non-null iff the target was activated (0 when nothing was restored).
        let activated = body(.refused(.stopped)) { $0.returnUs = nil }
        #expect(activated.returnUs == 0)
        let notActivated = body(.refused(.stopped)) {
            $0.focusChange = false
            $0.returnUs = nil
        }
        #expect(notActivated.returnUs == nil)
    }

    @Test func handleRepliesOnItsQueueAndIgnoresOtherMessages() throws {
        let rig = BringRig()
        rig.service.handle(try observeMessage())
        rig.service.handle(try bringMessage())
        #expect(rig.outbox.done.wait(timeout: .now() + 5) == .success)
        rig.service.queue.sync {}
        #expect(rig.outbox.messages.count == 1)
        let observe = try observeMessage()
        #expect(rig.service.queue.sync { rig.service.reply(to: observe) } == nil)
    }

    @Test func abortAndInProgressGoToTheEngine() {
        let rig = BringRig()
        rig.service.abort()
        rig.service.abort()
        #expect(rig.runner.aborts == 2)
        #expect(!rig.service.inProgress)
        rig.runner.running = true
        #expect(rig.service.inProgress)
    }
}
