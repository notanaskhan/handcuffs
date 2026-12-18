import Dispatch
import Foundation
import HCProtocol
import HCReach
import HCStop

/// What the `bring_forward` ladder reads besides the request (F053; the same Live, ticket and sleep state the
/// act path uses: one `ArmTag`, one `FocusLease`, one `HoldSlot`, one `SleepGap` per process).
public struct BringForwardGates: Sendable {
    public var latch: StopLatch
    public var arming: LiveArming
    public var armTag: ArmTag
    /// The bring-forward's own replay window (never the act path's: ADR 0033).
    public var replay: ReplayWindow
    public var lease: FocusLease
    public var hold: HoldSlot
    public var verify: @Sendable (HCMessage) -> RefusalReason?
    public var nowNs: @Sendable () -> Int64
    public var slept: @Sendable () -> Bool
    public var onSleep: @Sendable () -> Void
    public var secureInput: @Sendable () -> Bool
    /// fix-f053-activation D5: each engine run's report, for the client's event log (counts and codes only).
    public var onReport: @Sendable (BringForwardReport) -> Void

    public init(
        latch: StopLatch, arming: LiveArming, armTag: ArmTag, replay: ReplayWindow, lease: FocusLease,
        hold: HoldSlot, verify: @escaping @Sendable (HCMessage) -> RefusalReason?,
        nowNs: @escaping @Sendable () -> Int64, slept: @escaping @Sendable () -> Bool,
        onSleep: @escaping @Sendable () -> Void, secureInput: @escaping @Sendable () -> Bool,
        onReport: @escaping @Sendable (BringForwardReport) -> Void = { _ in }
    ) {
        self.latch = latch
        self.arming = arming
        self.armTag = armTag
        self.replay = replay
        self.lease = lease
        self.hold = hold
        self.verify = verify
        self.nowNs = nowNs
        self.slept = slept
        self.onSleep = onSleep
        self.secureInput = secureInput
        self.onReport = onReport
    }
}

/// The client's `bring_forward` handler (F052, F053; ADR 0001, 0024, 0033, 0037; contract docs/sprints/F053.md
/// Rev 1 § 2.1 with Rev 3). The only way a bring-forward starts: a ticketed message from the brain. On its own
/// serial queue, per request, first failure wins:
/// 1 the Mac slept since arm (ends Live) `stopped` · 2 latch `stopped` · 3 not Live `not_armed` · 4 ticket MAC
/// `bad_ticket` · 5 arm id `bad_ticket` · 6 expired or more than 2 s ahead `expired` · 7 replay window
/// (recorded only now) `replayed` / `busy` · 8 a hold exists, or the focus lease is taken (an act or a restore
/// in flight) `busy` · 9 Private mode `private_mode` · 10 our own app `wrong_app` · 11 Secure Event Input
/// `secure_field` · 12 latch and Live again · 13 the engine's bring step, holding the target in front on `ok`.
/// The lease is held from row 8 through the bring step. A hold that can't be stored (Live ended meanwhile) is
/// restored at once. The reply goes out after the engine, with the request's agent id.
/// `bring_back` (protocol v1.5) is the brain's turn-end release: ungated, on the same queue, it restores only a
/// hold whose agent and action id match (else `none`) and answers `bring_back_done` with closed values only.
public final class BringForwardService: @unchecked Sendable {
    public static let queueLabel = "handcuffs.bring"

    public let queue = DispatchQueue(label: queueLabel, qos: .userInitiated)
    private let runner: any BringForwardRunner
    private let gates: BringForwardGates
    private let privacy: PrivacyMirror
    private let own: OwnApps
    private let send: @Sendable (HCMessage) -> Void

    public init(
        runner: any BringForwardRunner, gates: BringForwardGates, privacy: PrivacyMirror, own: OwnApps,
        send: @escaping @Sendable (HCMessage) -> Void
    ) {
        self.runner = runner
        self.gates = gates
        self.privacy = privacy
        self.own = own
        self.send = send
    }

    /// The bridge's `onMessage`: hands `bring_forward` and `bring_back` to the queue; ignores everything else.
    public func handle(_ message: HCMessage) {
        switch message.body {
        case .bringForward, .bringBack: break
        default: return
        }
        queue.async {
            if let reply = self.reply(to: message) { self.send(reply) }
        }
    }

    /// The reply to one `bring_forward` or `bring_back` (nil for any other message). Call it on `queue`.
    public func reply(to message: HCMessage) -> HCMessage? {
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        switch message.body {
        case .bringForward(let body):
            let done = answer(body, agent: message.agent, message: message)
            return HCMessage(
                id: HCMessage.makeID(), agent: message.agent, tsNs: tsNs, body: .bringForwardDone(done))
        case .bringBack(let body):
            let done = Self.back(
                releaseHold(agent: message.agent, actionID: body.actionId), actionID: body.actionId)
            return HCMessage(
                id: HCMessage.makeID(), agent: message.agent, tsNs: tsNs, body: .bringBackDone(done))
        default:
            return nil
        }
    }

    /// F053 (v1.5): the restore step's result on the wire. Closed values only; never a bundle id.
    public static func back(_ result: ReleaseResult, actionID: String) -> BringBackDoneBody {
        switch result {
        case .restored(let micros): .restored(actionID: actionID, returnUs: micros)
        case .leftAlone(let reason): .leftAlone(actionID: actionID, reason: Self.wire(reason))
        case .none: .none(actionID: actionID)
        }
    }

    private static func wire(_ reason: ReleaseReason) -> BringBackReason {
        switch reason {
        case .userMoved: .userMoved
        case .secureInput: .secureInput
        case .homeGone: .homeGone
        case .unknownFront: .unknownFront
        }
    }

    /// Stops a bring step in flight and restores a hold (SessionGuard's after-release and after-disarm steps:
    /// every stop path, disarm, peer loss, signal exit). Idempotent.
    /// `reason`: the stop that ended the session. Only the user's own stop gestures (double Esc, the menu or
    /// button Stop) forgive the input that was the gesture itself (security re-check item 8); a crash, peer
    /// loss, signal or disarm (no reason) never activates home over the user's typing.
    public func abort(reason: StopReason? = nil, atNs: UInt64 = DispatchTime.now().uptimeNanoseconds) {
        runner.abort()
        let userStop = reason == .doubleEsc || reason == .manual
        _ = releaseHold(stoppedAtNs: userStop ? atNs : nil)
    }

    /// F053: the restore step for this process's hold, once (take-once). With `agent` and `actionID`, only a
    /// matching hold (the `bring_back` path); without, any hold (the stop paths). Ungated: it works while
    /// stopped or unarmed, and only ever acts on the stored record. `.none` when there is nothing to restore.
    public func releaseHold(agent: String? = nil, actionID: String? = nil, stoppedAtNs: UInt64? = nil)
        -> ReleaseResult
    {
        guard let entry = gates.hold.take(agent: agent, actionID: actionID) else { return .none }
        // Acts are refused `busy` while the restore step runs; a stop path never waits for the lease.
        let took = gates.lease.tryTake(.restore)
        defer { if took { gates.lease.release(.restore) } }
        return runner.release(entry.record, movedAway: entry.movedAway(stoppedAtNs: stoppedAtNs))
    }

    /// The bring step or a restore step is running (F054's typing hold reads this). Never the hold itself.
    public var inProgress: Bool { runner.inProgress }

    private func held() -> RefusalReason? {
        if gates.latch.isStopped { return .stopped }
        if !gates.arming.isLive { return .notArmed }
        return nil
    }

    private func answer(_ body: BringForwardBody, agent: String, message: HCMessage) -> BringForwardDoneBody {
        func refuse(_ reason: RefusalReason) -> BringForwardDoneBody {
            BringForwardDoneBody(
                actionID: body.actionId, status: .refused, reason: reason, homeBundleId: nil, reachUs: nil,
                returnUs: nil)
        }
        if gates.slept() {
            gates.onSleep()
            return refuse(.stopped)
        }
        if gates.latch.checkAct() != nil { return refuse(.stopped) }
        if !gates.arming.isLive { return refuse(.notArmed) }
        if gates.verify(message) != nil { return refuse(.badTicket) }
        if !gates.armTag.matches(body.armId) { return refuse(.badTicket) }
        let now = gates.nowNs()
        if now > body.expiresNs || body.expiresNs - now > ActChecks.ttlNs { return refuse(.expired) }
        switch gates.replay.record(body.actionId, expiresNs: body.expiresNs, now: now) {
        case .fresh: break
        case .replayed: return refuse(.replayed)
        case .full: return refuse(.busy)
        }
        if gates.hold.isHolding { return refuse(.busy) }
        guard gates.lease.tryTake(.bringForward) else { return refuse(.busy) }
        defer { gates.lease.release(.bringForward) }
        let bundleID = body.app.bundleId
        let state = privacy.state
        switch state {
        case .off: break
        case .invalid: return refuse(.privateMode)
        case .app(let only): if !PrivateLatch.same(bundleID, only) { return refuse(.privateMode) }
        }
        let pid = body.app.pid.flatMap { Int32(exactly: $0) }
        if own.contains(pid: pid ?? -1, bundleID: bundleID) { return refuse(.wrongApp) }
        if gates.secureInput() { return refuse(.secureField) }
        if let reason = held() { return refuse(reason) }
        // v1.5 `hold` (MAC-covered): the brain always sends true (ADR 0037); false is the F052 combined path.
        let report = runner.run(
            BringForwardRequest(
                agent: agent, actionID: body.actionId, bundleID: bundleID, pid: pid, waitMs: body.waitMs,
                hold: body.hold))
        gates.onReport(report)
        if let record = report.hold, !gates.hold.store(record, armID: body.armId) {
            // Live ended (or another hold appeared) during the bring step: never leave the user stranded.
            let undone = runner.release(record, movedAway: false)
            var returnUs: Int64 = 0
            if case .restored(let micros) = undone { returnUs = micros }
            return BringForwardDoneBody(
                actionID: body.actionId, status: .refused, reason: held() ?? .stopped, homeBundleId: nil,
                reachUs: report.span.reachUs, returnUs: returnUs)
        }
        return Self.done(report, actionID: body.actionId, privacy: state)
    }

    /// The deterministic wire mapping (F052 contract table, Rev 2 item 7 and optional items).
    /// - `return_us` is non-null iff something actually moved (fix-f053-activation C0, amending F052 Rev 2
    ///   item 7): the target was seen in front, or a restore activation ran (`restored` or `failed`). 0 when
    ///   nothing had to be restored, and 0 for a hold (activated, not yet restored; ADR 0037). An accepted
    ///   request macOS never acted on (cooperative activation) is null. The brain records
    ///   `focus_change = (return_us != null)`.
    /// - A wait that ran out with the target never in front is `failed` (the activation didn't take);
    ///   with the target in front it's `timeout`.
    /// - `home_bundle_id` is null in Private mode unless home is the private app, and null when it isn't a
    ///   schema bundle id.
    public static func done(_ report: BringForwardReport, actionID: String, privacy: PrivateLatch.State)
        -> BringForwardDoneBody
    {
        let span = report.span
        let status: BringForwardStatus
        var reason: RefusalReason?
        switch report.outcome {
        case .ok, .alreadyReachable: status = .ok
        case .timedOut: status = span.targetFrontUs == nil ? .failed : .timeout
        case .failed, .refused(.noHome): status = .failed
        case .refused(let refusal):
            status = .refused
            reason = Self.reason(refusal)
        }
        let home: String? =
            switch privacy {
            case .off: span.homeBundleID
            case .invalid: nil
            case .app(let only): span.homeBundleID.flatMap { PrivateLatch.same($0, only) ? $0 : nil }
            }
        // The schema's bundle_id is narrower than what apps may use: anything else is reported as unknown.
        let wireHome = home.flatMap { PrivateLatch.isBundleID($0) ? $0 : nil }
        return BringForwardDoneBody(
            actionID: actionID, status: status, reason: reason, homeBundleId: wireHome, reachUs: span.reachUs,
            returnUs: Self.moved(report) ? (span.returnUs ?? 0) : nil)
    }

    /// C0: the target came to the front (an `ok` bring always did: reach needs it on stage), or a restore
    /// activation was made.
    static func moved(_ report: BringForwardReport) -> Bool {
        let span = report.span
        guard span.focusChange else { return false }
        if case .ok = report.outcome { return true }
        return span.targetFrontUs != nil || span.restore == .restored || span.restore == .failed
    }

    private static func reason(_ refusal: BringForwardRefusal) -> RefusalReason {
        switch refusal {
        case .stopped: .stopped
        case .userSwitched: .focusChanged
        case .ownApp: .wrongApp
        case .unreachable, .notRunning, .hidden, .notActivatable, .targetIsFrontmost, .notTrusted, .noHome:
            .unreachable
        }
    }
}
