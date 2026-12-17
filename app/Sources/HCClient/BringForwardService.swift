import Dispatch
import Foundation
import HCProtocol
import HCReach

/// The client's `bring_forward` handler (F052, ADR 0001, ADR 0024; contract docs/sprints/F052.md "The
/// handler" and Rev 2). It is the only way a bring-forward starts: a message from the brain, which F053
/// routes through the gate. On its own serial queue, per request, in this order, before the engine runs:
/// stopped → not armed → ticket → a repeated `action_id` (`stale`) → Private mode (`wrong_app`) → our own
/// app (`wrong_app`). The reply goes out after the engine's settle, with the request's agent id.
public final class BringForwardService: @unchecked Sendable {
    public static let queueLabel = "handcuffs.bring"
    /// How many recent `action_id`s are remembered for the replay check.
    public static let remembered = 256

    public let queue = DispatchQueue(label: queueLabel, qos: .userInitiated)
    private let runner: any BringForwardRunner
    private let isStopped: @Sendable () -> Bool
    private let isArmed: @Sendable () -> Bool
    private let verify: @Sendable (HCMessage) -> RefusalReason?
    private let privacy: PrivacyMirror
    private let own: OwnApps
    private let send: @Sendable (HCMessage) -> Void
    /// Touched only on `queue`.
    private var seen: [String] = []

    public init(
        runner: any BringForwardRunner, isStopped: @escaping @Sendable () -> Bool,
        isArmed: @escaping @Sendable () -> Bool, verify: @escaping @Sendable (HCMessage) -> RefusalReason?,
        privacy: PrivacyMirror, own: OwnApps, send: @escaping @Sendable (HCMessage) -> Void
    ) {
        self.runner = runner
        self.isStopped = isStopped
        self.isArmed = isArmed
        self.verify = verify
        self.privacy = privacy
        self.own = own
        self.send = send
    }

    /// The bridge's `onMessage`: hands `bring_forward` to the queue; ignores everything else.
    public func handle(_ message: HCMessage) {
        guard case .bringForward = message.body else { return }
        queue.async {
            if let reply = self.reply(to: message) { self.send(reply) }
        }
    }

    /// The reply to one `bring_forward` (nil for any other message). Call it on `queue`.
    public func reply(to message: HCMessage) -> HCMessage? {
        guard case .bringForward(let body) = message.body else { return nil }
        let done = answer(body, agent: message.agent, message: message)
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        return HCMessage(
            id: HCMessage.makeID(), agent: message.agent, tsNs: tsNs, body: .bringForwardDone(done))
    }

    /// Stops a bring-forward in flight and puts the user back (SessionGuard's after-release step).
    public func abort() { runner.abort() }

    /// True from the activate call through settle (F054's typing hold reads this).
    public var inProgress: Bool { runner.inProgress }

    private func answer(_ body: BringForwardBody, agent: String, message: HCMessage) -> BringForwardDoneBody {
        func refuse(_ reason: RefusalReason) -> BringForwardDoneBody {
            BringForwardDoneBody(
                actionID: body.actionId, status: .refused, reason: reason, homeBundleId: nil, reachUs: nil,
                returnUs: nil)
        }
        if isStopped() { return refuse(.stopped) }
        if !isArmed() { return refuse(.notArmed) }
        if let reason = verify(message) { return refuse(reason) }
        if seen.contains(where: { PrivateLatch.same($0, body.actionId) }) { return refuse(.stale) }
        seen.append(body.actionId)
        if seen.count > Self.remembered { seen.removeFirst(seen.count - Self.remembered) }
        let bundleID = body.app.bundleId
        let state = privacy.state
        switch state {
        case .off: break
        case .invalid: return refuse(.wrongApp)
        case .app(let only): if !PrivateLatch.same(bundleID, only) { return refuse(.wrongApp) }
        }
        let pid = body.app.pid.flatMap { Int32(exactly: $0) }
        if own.contains(pid: pid ?? -1, bundleID: bundleID) { return refuse(.wrongApp) }
        let report = runner.run(
            BringForwardRequest(
                agent: agent, actionID: body.actionId, bundleID: bundleID, pid: pid, waitMs: body.waitMs))
        return Self.done(report, actionID: body.actionId, privacy: state)
    }

    /// The deterministic wire mapping (contract table, Rev 2 item 7 and optional items).
    /// - `return_us` is non-null iff the target was activated (`span.focusChange`): 0 when nothing had to be
    ///   restored. F053 records `focus_change = (return_us != null)`.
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
            returnUs: span.focusChange ? (span.returnUs ?? 0) : nil)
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
