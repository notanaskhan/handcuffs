import Dispatch
import Foundation
import HCAccess
import HCProtocol
import HCReach

/// Exit codes the client uses to tell the brain something without a message (F029 Rev 2 item 2).
public enum ClientExit {
    /// Accessibility isn't granted. The client prints nothing; the brain maps this code to the
    /// grant-Accessibility message and exits 3 itself.
    public static let exitAccessibilityNotTrusted: Int32 = 3
    /// F033: a message handler (the act path) threw; the client stopped, released and closed first.
    public static let exitStoppedOnError: Int32 = 4
    /// F069 (ADR 0049): a `quit` Apple Event reached the overlay's app delegate; the guard stopped, released
    /// and closed first. The brain reports it as a stop (exit 15), never a crash.
    public static let quitEvent: Int32 = 6
}

/// What one observe request came to.
public enum ObserveResult: Sendable, Equatable {
    case observed(ObservationBody)
    /// Accessibility isn't granted: the client exits 3.
    case notTrusted
    /// Private mode refused it (F042): nothing read, nothing sent.
    case refused
    /// The stop latch was set before or during the walk (F034): nothing more read, nothing sent.
    case stopped
    /// F069: the target is handcuffs's own process or bundle: nothing read, nothing sent.
    case ownApp
}

/// The client's `observe` handler (F029). Per request, on its own serial background queue (never the bridge
/// queue, the stop tap's queue or the main thread):
/// 1. `Reach.check` for the bundle (and pid, if given; the brain sends null and the check fails closed on
///    several instances). Not trusted for Accessibility → `terminate(3)`, nothing sent.
/// 2. Only when reach is `ok`: `Walker.walk` (F023 bounds, F024 secure fields, F025 identity), with the
///    request's budget capped at 250 ms; then `Reach.reconcile` with the root windows the walk saw.
/// 3. Rows → elements (refs e1…eN, fingerprints), one gen per observation from the single `GenCounter`,
///    `walk_us` and `truncated` from the walk, all through `ObservationGate.assemble`.
/// A non-ok reach sends an observation with no elements; the brain ignores `capability` for it.
///
/// Private mode (F042): `PrivateLatch.admits` runs first, before any workspace, AX or walk call. A refused
/// request sends nothing, never terminates and only calls `refused` (a fixed line in the real client). In
/// Private mode the walk also needs a pid that Reach pinned for exactly the private app; otherwise the
/// no-elements observation is sent (contract Rev 3).
///
/// Stop (F034): `isStopped` (the client's one StopLatch) is checked before anything is read and, through
/// the walk, before every backend call (the budget's points). A stopped observe sends nothing and only calls
/// `stopped` (a fixed line in the real client).
///
/// F179: a reachable observation carries the target app's own language (`language`, `AppLanguage`), and the
/// verified pid with its launch date is kept (`verified`) for the pre-act check (`preAct`, on this queue),
/// which re-runs `Reach.check` fresh for every act and records one `pre_act_reach` span.
///
/// F051 (protocol v1.4 `observe.step`): a step observe (the brain's fresh look right before an act) answers
/// like any other but leaves `verified` and the `StepRecords` entry as the turn's observation set them; only
/// its gen counts toward the highest gen issued.
public final class ObserveService: @unchecked Sendable {
    public static let queueLabel = "handcuffs.observe"
    /// Set on the observe queue, so tests (and assertions) can tell they run there.
    public static let queueKey = DispatchSpecificKey<String>()
    public static let maxWalkBudgetMs = 250
    /// Wire limit for app names and window titles (`Name`, 255 code points).
    static let nameMax = 255

    public let queue: DispatchQueue
    private let reach: (Int32?, String) throws(ReachError) -> ReachResult
    private let walk: (Int32, WalkLimits) -> WalkResult
    private let appName: (Int32) -> String?
    private let send: @Sendable (HCMessage) -> Void
    private let terminate: @Sendable (Int32) -> Void
    private let refused: @Sendable () -> Void
    private let isStopped: @Sendable () -> Bool
    private let stoppedNotice: @Sendable () -> Void
    /// Touched only on `queue`.
    private var gens = GenCounter()
    /// Touched only on `queue`.
    private var privacy: PrivateLatch
    /// F065: the Electron capability probe; nil leaves every capability native.
    private let probe: ElectronProbe?
    /// F052: the bring-forward handler's copy of `privacy`, updated whenever the latch changes.
    private let privacyMirror: PrivacyMirror?
    /// F049: what each `ok` observation saw (the step start), read by the act ladder; nil in older tests.
    public var steps: StepRecords?
    /// F049: the frontmost pid (AX) and the target's window bounds at that observation.
    public var stepFacts: (frontmost: @Sendable () -> Int32?, bounds: @Sendable (Int32) -> [Rect])?
    /// F053: run once per observe (turn or step) after the reach check: a held bring-forward's switch-away read.
    public var frontWatch: (@Sendable () -> Void)?
    /// F069: our own processes and bundles (the overlay's windows are the client's): never walked.
    public var own: OwnApps?
    /// F069: the own-app refusal's fixed line (no pid, no name).
    public var ownRefused: @Sendable () -> Void = { fputs(ObserveService.ownRefusedLine + "\n", stderr) }
    public static let ownRefusedLine = "handcuffs client: observe refused (handcuffs's own app)"
    /// F179 (b): the app's own language for a verified process; nil (the default) reports null.
    private let language: (@Sendable (RunningApp) -> String?)?
    private let appFacts: (Int32) -> RunningApp?
    /// F179 (d): one span per pre-act check (code, µs), and the clock that times it.
    private let preActSpan: @Sendable (String, Int64) -> Void
    private let nowNs: @Sendable () -> UInt64
    /// The process the last reachable observation verified. Touched only on `queue`.
    public private(set) var verified: VerifiedApp?

    public convenience init<
        Workspace: WorkspaceBackend, Counter: AXWindowCounter, Backend: AXBackend, WalkClock: Clock<Duration>
    >(
        workspace: Workspace, counter: Counter, backend: Backend, clock: WalkClock,
        send: @escaping @Sendable (HCMessage) -> Void, terminate: @escaping @Sendable (Int32) -> Void,
        privateMode: PrivateLatch = PrivateLatch(), refused: @escaping @Sendable () -> Void = {},
        isStopped: @escaping @Sendable () -> Bool = { false }, stopped: @escaping @Sendable () -> Void = {},
        probe: ElectronProbe? = nil, privacyMirror: PrivacyMirror? = nil,
        language: (@Sendable (RunningApp) -> String?)? = nil,
        preActSpan: @escaping @Sendable (String, Int64) -> Void = { _, _ in }
    ) {
        self.init(
            workspace: workspace, counter: counter, backend: backend, clock: clock, send: send,
            terminate: terminate, privateMode: privateMode, refused: refused, isStopped: isStopped,
            stopped: stopped, probe: probe, privacyMirror: privacyMirror, language: language,
            preActSpan: preActSpan, reachOverride: nil)
    }

    /// `reachOverride` is for tests only (internal): it stands in for `Reach.check`.
    init<
        Workspace: WorkspaceBackend, Counter: AXWindowCounter, Backend: AXBackend, WalkClock: Clock<Duration>
    >(
        workspace: Workspace, counter: Counter, backend: Backend, clock: WalkClock,
        send: @escaping @Sendable (HCMessage) -> Void, terminate: @escaping @Sendable (Int32) -> Void,
        privateMode: PrivateLatch = PrivateLatch(), refused: @escaping @Sendable () -> Void = {},
        isStopped: @escaping @Sendable () -> Bool = { false }, stopped: @escaping @Sendable () -> Void = {},
        probe: ElectronProbe? = nil, privacyMirror: PrivacyMirror? = nil,
        language: (@Sendable (RunningApp) -> String?)? = nil,
        preActSpan: @escaping @Sendable (String, Int64) -> Void = { _, _ in },
        nowNs: @escaping @Sendable () -> UInt64 = { DispatchTime.now().uptimeNanoseconds },
        reachOverride: ((Int32?, String) throws(ReachError) -> ReachResult)?
    ) {
        let queue = DispatchQueue(label: Self.queueLabel, qos: .userInitiated)
        queue.setSpecific(key: Self.queueKey, value: Self.queueLabel)
        self.queue = queue
        // if/else, not `??`: Swift 6.4.4 crashes in SILGen on a typed-throws closure inside
        // `??`'s autoclosure.
        if let reachOverride {
            reach = reachOverride
        } else {
            reach = { pid, bundleID throws(ReachError) in
                try Reach.check(pid: pid, bundleID: bundleID, workspace: workspace, ax: counter)
            }
        }
        walk = { pid, limits in
            Walker.walk(pid: pid, backend: backend, limits: limits, clock: clock, isCancelled: isStopped)
        }
        appName = { pid in workspace.runningApp(pid: pid)?.name }
        appFacts = { pid in workspace.runningApp(pid: pid) }
        self.language = language
        self.preActSpan = preActSpan
        self.nowNs = nowNs
        self.send = send
        self.terminate = terminate
        self.privacy = privateMode
        self.refused = refused
        self.isStopped = isStopped
        self.stoppedNotice = stopped
        self.probe = probe
        self.privacyMirror = privacyMirror
    }

    /// The bridge's `onMessage`: hands `observe` requests to the observe queue; ignores everything else.
    public func handle(_ message: HCMessage) {
        guard case .observe(let body) = message.body else { return }
        let agent = message.agent
        queue.async { self.respond(to: body, agent: agent) }
    }

    private func respond(to request: ObserveBody, agent: String) {
        let body: ObservationBody
        switch observe(request, agent: agent) {
        case .observed(let observed): body = observed
        case .notTrusted: return terminate(ClientExit.exitAccessibilityNotTrusted)
        case .refused: return refused()
        case .stopped: return stoppedNotice()
        case .ownApp: return ownRefused()
        }
        // Security review LOW (d): a latch set after the walk's last read still keeps the observation home.
        guard !isStopped() else { return stoppedNotice() }
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        send(HCMessage(id: HCMessage.makeID(), agent: agent, tsNs: tsNs, body: .observation(body)))
    }

    /// One observation, `notTrusted` for Accessibility, or `refused` by Private mode. Runs on `queue` only.
    /// `agent` is the request's agent id (F065: it holds the Electron flag lease); nil never sets the flag.
    public func observe(_ request: ObserveBody, agent: String? = nil) -> ObserveResult {
        dispatchPrecondition(condition: .onQueue(queue))
        guard !isStopped() else { return .stopped }
        let admitted = privacy.admits(request)
        privacyMirror?.update(privacy.state)
        guard admitted else { return .refused }
        let bundleID = request.app.bundleId
        probe?.note(agent: agent, bundleID: bundleID)
        var checked: ReachResult
        do {
            checked = try reach(request.app.pid.flatMap { Int32(exactly: $0) }, bundleID)
        } catch {
            return .notTrusted
        }
        frontWatch?()
        if let own, own.contains(pid: checked.pid ?? -1, bundleID: bundleID) { return .ownApp }
        // S-13: in Private mode, never walk a process not pinned to exactly the private app. `ok` becomes
        // `off_space` (no elements); a result for another bundle is then reported `not_running` by assemble.
        let pinned = privacy.app.map { only in
            checked.pid != nil && PrivateLatch.same(checked.bundleID, only)
        }
        if pinned == false { checked = checked.reconciled(walkedRootWindows: 0) }
        let gen = gens.next()
        steps?.noteGen(gen)
        let name = checked.pid.flatMap(appName).map { Self.capped($0) }.flatMap { $0.isEmpty ? nil : $0 }
        let app = AppRef(bundleId: bundleID, pid: nil, name: name ?? Self.capped(bundleID))
        // F051 (protocol v1.4): a step observe reads and answers, but never replaces what the turn's observation
        // recorded for the act ladder (rows 10-12 keep comparing against the turn).
        let turn = !request.step
        guard ObservationGate.shouldWalk(checked.code), let pid = checked.pid else {
            if turn { verified = nil }
            return .observed(
                ObservationGate.assemble(
                    gen: gen, app: app, reach: checked, window: nil, capability: .axPartial, elements: [],
                    truncated: false, walkUs: 0))
        }
        var limits = WalkLimits()
        limits.budget = .milliseconds(min(max(request.budgetMs, 1), Self.maxWalkBudgetMs))
        let walked = walk(pid, limits)
        if walked.cancelled { return .stopped }
        if turn, let steps, let stepFacts {
            steps.note(
                pid: pid,
                StepRecords.Entry(frontmostPID: stepFacts.frontmost(), bounds: stepFacts.bounds(pid)),
                gen: gen)
        }
        // Root windows are the rows at depth 0 (empty AX path). A window whose own row was not emitted is
        // not counted, which can only turn `ok` into `off_space` (fail closed).
        let roots = walked.rows.filter { $0.axPath.isEmpty }
        let window = roots.first.map {
            WindowInfo(
                title: $0.label.map { Self.capped($0) },
                frame: Rect(x: $0.frame.x, y: $0.frame.y, w: $0.frame.w, h: $0.frame.h))
        }
        var body = ObservationGate.assemble(
            gen: gen, app: app, reach: checked.reconciled(walkedRootWindows: roots.count), window: window,
            capability: capability(walked, pid: pid, agent: agent),
            elements: ObservationRows.elements(from: walked.rows),
            truncated: walked.truncated, walkUs: Int64(walked.walkMicros))
        if body.reach == .ok {
            if turn {
                verified = VerifiedApp(pid: pid, bundleID: checked.bundleID, launchDate: checked.launchDate)
            }
            // Security review LOW: only for the very launch Reach verified (a reused pid is another app).
            body.appLanguage = appFacts(pid).flatMap { running in
                running.launchDate != nil && running.launchDate == checked.launchDate
                    ? language?(running) : nil
            }
        } else if turn {
            verified = nil
        }
        return .observed(body)
    }

    /// F191 Rev 1 R2: the apps handler's hop onto this queue: the latch transition `observe` uses for a named
    /// private app, the mirror update, and the state. Never called on this queue (no deadlock).
    public func appsLatch(privateApp: String?) -> PrivateLatch.State {
        dispatchPrecondition(condition: .notOnQueue(queue))
        return queue.sync {
            if let privateApp { privacy.latch(privateApp) }
            privacyMirror?.update(privacy.state)
            return privacy.state
        }
    }

    /// F191 Rev 1 R2: the latch, read-only (the apps handler's second hop, after its listing).
    public func latchState() -> PrivateLatch.State {
        dispatchPrecondition(condition: .notOnQueue(queue))
        return queue.sync { privacy.state }
    }

    /// F179 (d): the reach check right before one act, on this queue, fresh every time; one span each.
    public func preAct(_ app: AppTarget) -> PreActReach.Outcome {
        dispatchPrecondition(condition: .onQueue(queue))
        let start = nowNs()
        let outcome = PreActReach.decide(app: app, verified: verified, check: reach)
        let micros = Int64(clamping: (nowNs() &- start) / 1_000)
        preActSpan(outcome.code, micros)
        return outcome
    }

    /// The probe's class for an Electron app, else the native one.
    private func capability(_ walked: WalkResult, pid: Int32, agent: String?) -> ObservationCapability {
        let electron = probe?.capability(
            agent: agent, pid: pid, walked: walked, privateMode: privacy.state != .off, stopped: isStopped())
        return electron ?? Self.capability(walked)
    }

    /// `opaque` when the walk found nothing, `ax_partial` when it was cut short or had failed reads.
    static func capability(_ walked: WalkResult) -> ObservationCapability {
        if walked.rows.isEmpty { return .opaque }
        return walked.truncated || walked.errors > 0 ? .axPartial : .axRich
    }

    /// At most `nameMax` Unicode scalars (the wire counts code points).
    static func capped(_ text: String) -> String {
        var scalars = String.UnicodeScalarView()
        scalars.append(contentsOf: text.unicodeScalars.prefix(nameMax))
        return String(scalars)
    }
}

extension ObserveService: AppsLatch {}
