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
/// Deferred: `onStop` → wire `stop` is F034; re-running Reach before acting (launchDate + bundle id) is F049.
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
    /// Touched only on `queue`.
    private var gens = GenCounter()

    public init<
        Workspace: WorkspaceBackend, Counter: AXWindowCounter, Backend: AXBackend, WalkClock: Clock<Duration>
    >(
        workspace: Workspace, counter: Counter, backend: Backend, clock: WalkClock,
        send: @escaping @Sendable (HCMessage) -> Void, terminate: @escaping @Sendable (Int32) -> Void
    ) {
        let queue = DispatchQueue(label: Self.queueLabel, qos: .userInitiated)
        queue.setSpecific(key: Self.queueKey, value: Self.queueLabel)
        self.queue = queue
        reach = { pid, bundleID throws(ReachError) in
            try Reach.check(pid: pid, bundleID: bundleID, workspace: workspace, ax: counter)
        }
        walk = { pid, limits in Walker.walk(pid: pid, backend: backend, limits: limits, clock: clock) }
        appName = { pid in workspace.runningApp(pid: pid)?.name }
        self.send = send
        self.terminate = terminate
    }

    /// The bridge's `onMessage`: hands `observe` requests to the observe queue; ignores everything else.
    public func handle(_ message: HCMessage) {
        guard case .observe(let body) = message.body else { return }
        let agent = message.agent
        queue.async { self.respond(to: body, agent: agent) }
    }

    private func respond(to request: ObserveBody, agent: String) {
        guard let body = observe(request) else {
            return terminate(ClientExit.exitAccessibilityNotTrusted)
        }
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        send(HCMessage(id: HCMessage.makeID(), agent: agent, tsNs: tsNs, body: .observation(body)))
    }

    /// One observation, or nil when the client is not trusted for Accessibility. Runs on `queue` only.
    public func observe(_ request: ObserveBody) -> ObservationBody? {
        dispatchPrecondition(condition: .onQueue(queue))
        let bundleID = request.app.bundleId
        let checked: ReachResult
        do {
            checked = try reach(request.app.pid.flatMap { Int32(exactly: $0) }, bundleID)
        } catch {
            return nil
        }
        let gen = gens.next()
        let name = checked.pid.flatMap(appName).map { Self.capped($0) }.flatMap { $0.isEmpty ? nil : $0 }
        let app = AppRef(bundleId: bundleID, pid: nil, name: name ?? Self.capped(bundleID))
        guard ObservationGate.shouldWalk(checked.code), let pid = checked.pid else {
            return ObservationGate.assemble(
                gen: gen, app: app, reach: checked, window: nil, capability: .axPartial, elements: [],
                truncated: false, walkUs: 0)
        }
        var limits = WalkLimits()
        limits.budget = .milliseconds(min(max(request.budgetMs, 1), Self.maxWalkBudgetMs))
        let walked = walk(pid, limits)
        // Root windows are the rows at depth 0 (empty AX path). A window whose own row was not emitted is
        // not counted, which can only turn `ok` into `off_space` (fail closed).
        let roots = walked.rows.filter { $0.axPath.isEmpty }
        let window = roots.first.map {
            WindowInfo(
                title: $0.label.map { Self.capped($0) },
                frame: Rect(x: $0.frame.x, y: $0.frame.y, w: $0.frame.w, h: $0.frame.h))
        }
        return ObservationGate.assemble(
            gen: gen, app: app, reach: checked.reconciled(walkedRootWindows: roots.count), window: window,
            capability: Self.capability(walked), elements: ObservationRows.elements(from: walked.rows),
            truncated: walked.truncated, walkUs: Int64(walked.walkMicros))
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
