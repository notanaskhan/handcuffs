import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCReach
import HCStop
import Testing

/// F052/F053: the client's `bring_forward` handler. Fakes only: the engine is a scripted runner; nothing is
/// activated. The ladder's gates are the real types (latch, Live, ArmTag, ReplayWindow, FocusLease, HoldSlot).
final class FakeRunner: BringForwardRunner, @unchecked Sendable {
    private let lock = NSLock()
    var report: BringForwardReport
    private(set) var requests: [BringForwardRequest] = []
    private(set) var releases: [(record: HoldRecord, movedAway: Bool)] = []
    private(set) var aborts = 0
    var running = false
    var releaseResult: ReleaseResult = .restored(returnUs: 40_000)
    /// Runs inside `run`, before it returns (a stop landing during the bring step).
    var duringRun: (() -> Void)?

    init(outcome: BringForwardOutcome = .ok, span: ((inout BringForwardSpan) -> Void)? = nil) {
        var made = BringForwardSpan(agent: "agt_main", actionID: "act_1", targetBundleID: bfNotes)
        made.homeBundleID = "com.apple.Terminal"
        made.focusChange = true
        made.reachUs = 145_000
        made.returnUs = 65_000
        span?(&made)
        report = BringForwardReport(outcome: outcome, span: made)
    }

    /// The report a held bring step gives: ok, return_us 0, and a record.
    static func holding(agent: String = "agt_main", action: String = "act_1") -> FakeRunner {
        let runner = FakeRunner { $0.returnUs = 0 }
        runner.report.hold = heldRecord(agent: agent, action: action)
        return runner
    }

    func run(_ request: BringForwardRequest) -> BringForwardReport {
        lock.withLock { requests.append(request) }
        duringRun?()
        return report
    }

    /// F185: the per-request stop the service passed (read by tests after the run).
    private(set) var cancelled: (@Sendable () -> Bool)?

    func run(_ request: BringForwardRequest, cancelled: @escaping @Sendable () -> Bool) -> BringForwardReport
    {
        lock.withLock { self.cancelled = cancelled }
        return run(request)
    }

    func release(_ record: HoldRecord, movedAway: Bool) -> ReleaseResult {
        lock.withLock {
            releases.append((record, movedAway))
            return releaseResult
        }
    }

    func abort() { lock.withLock { aborts += 1 } }
    var inProgress: Bool { running }
}

let bfNotes = "com.apple.Notes"
let bfFixture = "dev.hcfixture.FixtureApp"
let bfArmID = "msg_armarmarm0001"
let bfNow: Int64 = 1_000_000_000_000

func heldRecord(agent: String = "agt_main", action: String = "act_1") -> HoldRecord {
    HoldRecord(
        agent: agent, actionID: action,
        target: ActivationFacts(
            pid: 501, bundleID: bfNotes, launchDate: Date(timeIntervalSince1970: 1_800_000_000),
            terminated: false, hidden: false, regular: true),
        home: ActivationFacts(
            pid: 100, bundleID: "com.apple.Terminal", launchDate: Date(timeIntervalSince1970: 1_700_000_100),
            terminated: false, hidden: false, regular: true))
}

/// A `bring_forward` as the brain sends it (decoded from wire JSON, so it went through the schema).
func bringMessage(
    bundle: String = bfNotes, pid: Int? = 501, action: String = "act_1", agent: String = "agt_main",
    wait: Int = 800, armID: String = bfArmID, expires: Int64 = bfNow + 1_000_000_000, hold: Bool = true,
    taskSeq: Int64 = 1
) throws -> HCMessage {
    let pidText = pid.map(String.init) ?? "null"
    let json =
        "{\"agent\":\"\(agent)\",\"body\":{\"action_id\":\"\(action)\",\"app\":{\"bundle_id\":\"\(bundle)\","
        + "\"pid\":\(pidText)},\"decision_id\":\"dec_1\",\"ticket\":\"" + String(repeating: "ab", count: 32)
        + "\",\"arm_id\":\"\(armID)\",\"expires_ns\":\(expires),\"task_seq\":\(taskSeq)"
        + ",\"wait_ms\":\(wait),\"hold\":\(hold)},\"id\":\"msg_0001bring\",\"ts_ns\":1,\"type\":\"bring_forward\""
        + ",\"v\":1}"
    return try HCMessage.decode(line: Data(json.utf8))
}

/// A `bring_back` as the brain sends it (protocol v1.5), decoded from wire JSON.
func bringBackMessage(action: String = "act_1", agent: String = "agt_main") throws -> HCMessage {
    let json =
        "{\"agent\":\"\(agent)\",\"body\":{\"action_id\":\"\(action)\"},\"id\":\"msg_0002back\",\"ts_ns\":2,"
        + "\"type\":\"bring_back\",\"v\":1}"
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

/// The handler on the real gate types, armed (arm id `bfArmID`) unless told otherwise.
final class BringRig: @unchecked Sendable {
    let runner: FakeRunner
    let mirror: PrivacyMirror
    let outbox = BringOutbox()
    let latch = StopLatch()
    let arming = LiveArming()
    let armTag = ArmTag()
    let lease: FocusLease
    let hold: HoldSlot
    let replay: ReplayWindow
    private let lock = NSLock()
    private var state = (now: bfNow, ticketOK: true, slept: false, sleeps: 0, secure: false)
    private var reported: [BringForwardReport] = []
    private(set) var service: BringForwardService!
    /// fix-f053-activation D5: every report the service handed to its event hook.
    var reports: [BringForwardReport] { lock.withLock { reported } }

    init(
        runner: FakeRunner = FakeRunner(), armed: Bool = true, privacy: [String: String] = [:],
        own: OwnApps = OwnApps(pids: [999], bundleIDs: ["dev.handcuffs.client"]), replayCapacity: Int = 1024,
        lease: FocusLease = FocusLease(), fence: TaskFence? = nil, sharedMirror: PrivacyMirror? = nil
    ) {
        self.lease = lease
        self.runner = runner
        mirror = sharedMirror ?? PrivacyMirror(PrivateLatch(environment: privacy))  // F191: a shared mirror
        replay = ReplayWindow(capacity: replayCapacity)
        let arming = self.arming
        hold = HoldSlot(isLive: { arming.isLive }, armTag: armTag)
        if armed {
            _ = armTag.setOnce(bfArmID)
            _ = arming.tryArm()
        }
        let outbox = self.outbox
        let gates = BringForwardGates(
            latch: latch, arming: arming, armTag: armTag, replay: replay, lease: lease, hold: hold,
            verify: { [unowned self] _ in self.read { $0.ticketOK } ? nil : .badTicket },
            nowNs: { [unowned self] in self.read { $0.now } },
            slept: { [unowned self] in self.read { $0.slept } },
            onSleep: { [unowned self] in
                self.lock.withLock { self.state.sleeps += 1 }
                arming.end()
            },
            secureInput: { [unowned self] in
                self.lock.withLock { self.secureRead }?()
                return self.read { $0.secure }
            },
            onReport: { [unowned self] report in self.lock.withLock { self.reported.append(report) } },
            fence: fence)
        service = BringForwardService(
            runner: runner, gates: gates, privacy: mirror, own: own, send: { outbox.send($0) })
    }

    private func read<T>(_ value: ((now: Int64, ticketOK: Bool, slept: Bool, sleeps: Int, secure: Bool)) -> T)
        -> T
    {
        lock.withLock { value(state) }
    }

    var now: Int64 {
        get { read { $0.now } }
        set { lock.withLock { state.now = newValue } }
    }
    var ticketOK: Bool {
        get { read { $0.ticketOK } }
        set { lock.withLock { state.ticketOK = newValue } }
    }
    var slept: Bool {
        get { read { $0.slept } }
        set { lock.withLock { state.slept = newValue } }
    }
    var sleeps: Int { read { $0.sleeps } }
    private var secureRead: (() -> Void)?
    /// Runs inside the Secure Event Input read (an OS read: a stop or disarm landing during it).
    var onSecureRead: (() -> Void)? {
        get { lock.withLock { secureRead } }
        set { lock.withLock { secureRead = newValue } }
    }
    var secure: Bool {
        get { read { $0.secure } }
        set { lock.withLock { state.secure = newValue } }
    }

    func reply(_ message: HCMessage) -> BringForwardDoneBody? {
        guard let out = service.queue.sync(execute: { service.reply(to: message) }),
            case .bringForwardDone(let body) = out.body
        else { return nil }
        return body
    }
}

func refusedBody(_ reason: RefusalReason, action: String = "act_1") -> BringForwardDoneBody {
    BringForwardDoneBody(
        actionID: action, status: .refused, reason: reason, homeBundleId: nil, reachUs: nil, returnUs: nil)
}

extension HCClientTests {
    @Test func aGoodRequestRunsTheEngineWithTheAgentAndClaimAndHolds() throws {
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
                    agent: "agt_main", actionID: "act_1", bundleID: bfNotes, pid: 501, waitMs: 1000,
                    hold: true)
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

    @Test func theMirrorFollowsALatchMadeLater() throws {
        let rig = BringRig()
        rig.mirror.update(.app(bfFixture))
        #expect(rig.reply(try bringMessage(bundle: bfNotes)) == refusedBody(.privateMode))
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
        let held = body(.ok) { $0.returnUs = 0 }
        #expect(held.status == .ok && held.returnUs == 0)  // a hold: activated, not yet restored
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
        // fix-f053-activation (C0): an accepted activation that never landed and needed no restore is no focus
        // change: return_us is null (the brain neither counts it nor records focus_change).
        #expect(never.status == .failed && never.returnUs == nil)
        let restored = body(.timedOut) {
            $0.targetFrontUs = nil
            $0.reachUs = nil
            $0.restore = .restored
            $0.returnUs = 30_000
        }
        #expect(restored.status == .failed && restored.returnUs == 30_000)  // a restore activation ran
        let failedRestore = body(.failed(.homeNotRestored)) {
            $0.targetFrontUs = nil
            $0.restore = .failed
            $0.returnUs = 210_000
        }
        #expect(failedRestore.returnUs == 210_000)
        let landed = body(.timedOut) {
            $0.targetFrontUs = 20_000
            $0.restore = .notNeeded
            $0.returnUs = 0
        }
        #expect(landed.returnUs == 0)  // it came to the front: a focus change, even with nothing to restore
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
        // Focus-change rule (C0, amending F052 Rev 2 item 7): return_us is non-null iff something moved.
        let activated = body(.refused(.stopped)) { $0.returnUs = nil }
        #expect(activated.returnUs == nil)  // accepted, never seen in front, nothing restored
        let stoppedAfterLanding = body(.refused(.stopped)) {
            $0.targetFrontUs = 30_000
            $0.returnUs = nil
        }
        #expect(stoppedAfterLanding.returnUs == 0)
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

    @Test func abortStopsTheEngineAndReleasesTheHold() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        #expect(rig.hold.isHolding)
        rig.service.abort()
        rig.service.abort()
        #expect(rig.runner.aborts == 2)
        #expect(rig.runner.releases.count == 1)  // take-once: the second abort finds no hold
        #expect(!rig.hold.isHolding)
        #expect(!rig.service.inProgress)
        rig.runner.running = true
        #expect(rig.service.inProgress)
    }
}
