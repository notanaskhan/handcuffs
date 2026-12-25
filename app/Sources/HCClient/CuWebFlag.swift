import Foundation
import HCAccess
import HCReach

/// ADR 0082 (the browser trial's option a, docs/general-agent.md § 4): while Housefly works on a Chromium-family
/// browser, its fuller accessibility tree is on. Before a computer-use read of that app (`screen` context,
/// `hit_test`), the agent takes the `AXEnhancedUserInterface` lease (`AXFlagLease`: recorded before the write,
/// restored when the agent leaves the app, after 30 s without a read, on every stop and exit, and by the next
/// client start after a crash), and the first read waits (≤ `settleMs`) for the page's tree to appear and stop
/// growing. Never for our own apps, in Private mode, without Accessibility, with the off switch, or when the
/// flag was already on (VoiceOver's, never ours to turn off).
public final class CuWebFlag: @unchecked Sendable {
    public static let settleMs = 3000
    public static let pollMs = 100

    /// The page's tree right now: whether a web area is there and how many elements a bounded read saw.
    public struct Tree: Equatable, Sendable {
        public var hasPage: Bool
        public var count: Int

        public init(hasPage: Bool, count: Int) {
            self.hasPage = hasPage
            self.count = count
        }
    }

    public enum Outcome: Equatable, Sendable {
        case notChromium, refused, held
        case settled(waitedMs: Int)
    }

    let lease: AXFlagLease
    let backend: any AXFlagBackend
    let appFacts: @Sendable (Int32) -> RunningApp?
    let own: OwnApps
    let tree: @Sendable (Int32) -> Tree
    let sleepMs: @Sendable (Int) -> Void
    let privateMode: @Sendable () -> Bool
    let newSetsOff: Bool
    private let lock = NSLock()
    private var refusedKeys: Set<LaunchKey> = []

    public init(
        lease: AXFlagLease, backend: any AXFlagBackend, appFacts: @escaping @Sendable (Int32) -> RunningApp?,
        own: OwnApps, tree: @escaping @Sendable (Int32) -> Tree, sleepMs: @escaping @Sendable (Int) -> Void,
        privateMode: @escaping @Sendable () -> Bool, newSetsOff: Bool = false
    ) {
        self.lease = lease
        self.backend = backend
        self.appFacts = appFacts
        self.own = own
        self.tree = tree
        self.sleepMs = sleepMs
        self.privateMode = privateMode
        self.newSetsOff = newSetsOff
    }

    /// Called before a read of `pid` for `agent`. Blocks at most `settleMs` (only on the read that set it).
    @discardableResult
    public func prepare(agent: String, pid: Int32) -> Outcome {
        guard let facts = appFacts(pid), facts.pid == pid, let bundle = facts.bundleID,
            let launch = facts.launchDate, ChromiumHints.isChromium(bundle),
            !own.contains(pid: pid, bundleID: bundle)
        else { return .notChromium }
        let key = LaunchKey(
            pid: pid, bundleID: bundle, launchMs: ProcessFacts.millis(launch), flag: .enhancedUserInterface)
        guard ElectronProbe.validAgent(agent) else { return .refused }
        lease.observed(agent: agent, key: key)  // leaves this agent's leases on other apps
        if lease.holds(key) { return .held }
        if lock.withLock({ refusedKeys.contains(key) }) { return .refused }
        guard !privateMode(), !newSetsOff, backend.isTrusted() else { return .refused }
        switch lease.acquire(key, agent: agent) {
        case .held:
            return .settled(waitedMs: settle(pid))
        case .alreadyOn, .refused, .keptFailing:
            lock.withLock { _ = refusedKeys.insert(key) }  // final for this launch
            return .refused
        case .stopped, .capFull, .recordFailed:
            return .refused
        }
    }

    /// Polls until the page is there and its count held still for one poll, or `settleMs`.
    func settle(_ pid: Int32) -> Int {
        var waited = 0
        var before = tree(pid)
        while waited < Self.settleMs {
            sleepMs(Self.pollMs)
            waited += Self.pollMs
            let now = tree(pid)
            if now.hasPage, now.count == before.count { break }
            before = now
        }
        return waited
    }
}
