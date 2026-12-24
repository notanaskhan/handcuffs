import Foundation
import HCAccess
import HCProtocol
import HCReach

/// The Electron capability probe (F065, contract Rev 2, ADR 0017). Called by `ObserveService` after each
/// walk that reached `ok`; it never sleeps and never walks on its own: it re-measures with the next
/// observes' walks.
///
/// Per launch:
/// - not Electron, or our own app → `nil` (the native classification, unchanged);
/// - first walk already rich → no write;
/// - otherwise one `true` (every refusal in `refusal` checked first) → `pending`, reported `ax_partial`;
/// - an observe ≥ 2.5 s after the set whose walk grew → `responsive`; still no growth at ≥ 6.0 s →
///   `unresponsive` (`opaque` for Granola-like apps) and the flag goes off at once;
/// - `unresponsive` and `refused` are final for the launch; a launch released while `pending` or
///   `responsive` takes a new lease when it is targeted again and its walk isn't rich.
public final class ElectronProbe: @unchecked Sendable {
    public static let settle: Duration = .milliseconds(2500)
    public static let verdictAfter: Duration = .seconds(6)
    /// Exactly "1" turns new sets off (the F033 rule); replay and release still run.
    public static let offSwitchKey = "HC_NO_AX_FLAG"

    public enum State: Equatable, Sendable {
        case idle
        case pending(setAt: Duration, baselineRows: Int)
        case responsive
        case unresponsive
        case refused
    }

    /// Why no `true` was sent this time (tests read it; never logged with app data).
    public enum Skip: Equatable, Sendable {
        case stopped, privateMode, noAgent, offSwitch, untrusted, capFull, recordFailed, identity
        case setRefused
        /// The launch's earlier `false` still fails (security review MEDIUM): no new `true` yet.
        case keptFailing
    }

    private let lease: AXFlagLease
    private let backend: any AXFlagBackend
    private let fs: any BundleFS
    private let appFacts: @Sendable (Int32) -> RunningApp?
    private let own: OwnApps
    private let now: @Sendable () -> Duration
    private let newSetsOff: Bool
    private let lock = NSLock()
    private var states: [LaunchKey: State] = [:]
    private var electron: [LaunchKey: Bool] = [:]
    private var skips: [Skip] = []

    public init(
        lease: AXFlagLease, backend: any AXFlagBackend, fs: any BundleFS,
        appFacts: @escaping @Sendable (Int32) -> RunningApp?, own: OwnApps,
        now: @escaping @Sendable () -> Duration, newSetsOff: Bool = false
    ) {
        self.lease = lease
        self.backend = backend
        self.fs = fs
        self.appFacts = appFacts
        self.own = own
        self.now = now
        self.newSetsOff = newSetsOff
    }

    public static func offSwitch(environment: [String: String]) -> Bool {
        environment[offSwitchKey] == "1"
    }

    /// An agent id that may hold a lease: `^agt_[A-Za-z0-9_-]{1,64}$`, and not the reserved `agt_session`.
    public static func validAgent(_ agent: String?) -> Bool {
        guard let agent, agent != "agt_session", agent.hasPrefix("agt_") else { return false }
        let rest = agent.utf8.dropFirst(4)
        guard (1...64).contains(rest.count) else { return false }
        return rest.allSatisfy { byte in
            (0x41...0x5A).contains(byte) || (0x61...0x7A).contains(byte) || (0x30...0x39).contains(byte)
                || byte == 0x5F || byte == 0x2D
        }
    }

    public func state(_ key: LaunchKey) -> State? { lock.withLock { states[key] } }
    public var skipped: [Skip] { lock.withLock { skips } }

    /// Every admitted observe: the agent now targets `bundleID`, so it leaves leases on other apps.
    public func note(agent: String?, bundleID: String) {
        guard let agent, Self.validAgent(agent) else { return }
        lease.observed(agent: agent, bundleID: bundleID)
    }

    /// The capability for one walk of `pid`, or nil for the native classification.
    public func capability(
        agent: String?, pid: Int32, walked: WalkResult, privateMode: Bool, stopped: Bool
    ) -> ObservationCapability? {
        guard let facts = appFacts(pid), let bundleID = facts.bundleID, let launch = facts.launchDate,
            facts.pid == pid
        else { return nil }
        let key = LaunchKey(pid: pid, bundleID: bundleID, launchMs: ProcessFacts.millis(launch))
        guard !own.contains(pid: pid, bundleID: bundleID), isElectron(key, facts.bundlePath) else {
            return nil
        }
        let agentID = Self.validAgent(agent) ? agent : nil
        if let agentID { lease.observed(agent: agentID, key: key) }
        let shape = ElectronShape.classify(walked)
        return lock.withLock {
            let current = states[key] ?? .idle
            switch current {
            case .unresponsive, .refused:
                return shape
            case .responsive where lease.holds(key):
                return shape
            case .pending(let setAt, let baseline) where lease.holds(key):
                return verdict(key, setAt: setAt, baseline: baseline, walked: walked, shape: shape)
            case .idle, .responsive, .pending:
                guard shape != .axRich else {
                    if current != .idle { states[key] = .responsive }
                    return shape
                }
                if let skip = refusal(privateMode: privateMode, stopped: stopped, agent: agentID) {
                    skips.append(skip)
                    return shape
                }
                return start(key, agent: agentID ?? "", walked: walked, shape: shape)
            }
        }
    }

    private func verdict(
        _ key: LaunchKey, setAt: Duration, baseline: Int, walked: WalkResult, shape: ObservationCapability
    ) -> ObservationCapability {
        let elapsed = now() - setAt
        guard elapsed >= Self.settle else { return .axPartial }
        if ElectronShape.grew(baselineRows: baseline, rows: walked.rows.count) {
            states[key] = .responsive
            return shape
        }
        guard elapsed >= Self.verdictAfter else { return .axPartial }
        states[key] = .unresponsive
        lease.release(key)
        return shape
    }

    /// Safety checks before any write, in the contract's order (own app was checked before detection).
    private func refusal(privateMode: Bool, stopped: Bool, agent: String?) -> Skip? {
        if stopped { return .stopped }
        if privateMode { return .privateMode }
        if agent == nil { return .noAgent }
        if newSetsOff { return .offSwitch }
        if !backend.isTrusted() { return .untrusted }
        if lease.entryCount >= AXFlagLease.maxEntries { return .capFull }
        return nil
    }

    private func start(_ key: LaunchKey, agent: String, walked: WalkResult, shape: ObservationCapability)
        -> ObservationCapability
    {
        guard let facts = appFacts(key.pid), let bundle = facts.bundleID, let launch = facts.launchDate,
            PrivateLatch.same(bundle, key.bundleID), ProcessFacts.millis(launch) == key.launchMs
        else {
            skips.append(.identity)
            return shape
        }
        switch lease.acquire(key, agent: agent) {
        case .held:
            states[key] = .pending(setAt: now(), baselineRows: walked.rows.count)
            return .axPartial
        case .stopped: skips.append(.stopped)
        case .capFull: skips.append(.capFull)
        case .recordFailed: skips.append(.recordFailed)
        case .keptFailing: skips.append(.keptFailing)
        case .alreadyOn: skips.append(.setRefused)  // never for Electron's flag (it never reads as on)
        case .refused:
            skips.append(.setRefused)
            states[key] = .refused
        }
        return shape
    }

    private func isElectron(_ key: LaunchKey, _ bundlePath: String?) -> Bool {
        if let known = lock.withLock({ electron[key] }) { return known }
        let found = ElectronDetect.isElectron(bundlePath: bundlePath, fs: fs)
        lock.withLock { electron[key] = found }
        return found
    }
}
