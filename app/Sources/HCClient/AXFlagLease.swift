import Foundation
import HCAccess
import HCStop

/// Who has an app flag turned on by us (Electron's `AXManualAccessibility`, F065, contract Rev 2, ADR 0017;
/// Chromium's `AXEnhancedUserInterface`, ADR 0082: the key's `flag`), for which agents, and when it goes off.
///
/// - Every `true` is recorded first (`AXFlagRecords`); a set that can't be recorded isn't made.
/// - Exactly one `false` per `true`, never a `false` without our own `true`: Electron counts requests, and a
///   `false` at count 0 turns the tree off for everyone.
/// - `.maybeApplied` (a timed-out call) counts as applied, both ways, so no write is ever sent twice.
/// - A `false` that definitely failed while the app still runs is kept in the record (and in the cap), and
///   retried by `releaseAll` or by the next client start.
/// - An app that is gone (pid, bundle id or launch time changed) gets no call; its entry is dropped.
///
/// Release triggers: the last holder targets another app (`observed`), 30 s without an observe (`tick`),
/// every stop and exit (`releaseAll`, from `SessionGuard`'s after-release step), and an unresponsive verdict.
/// One lock guards everything, and AX calls run under it, so the guard queue and the observe queue never race
/// on one app; each call is bounded by the 0.15 s messaging timeout.
public final class AXFlagLease: @unchecked Sendable {
    public static let maxEntries = AXFlagJournal.maxEntries
    public static let idleLimit: Duration = .seconds(30)
    public static let releaseBudget: Duration = .milliseconds(500)
    public static let callTimeout: Duration = .milliseconds(150)

    public enum Acquire: Equatable, Sendable {
        case held
        case stopped
        case capFull
        case recordFailed
        case refused(AXFlagResult)
        /// An earlier `false` for this launch failed and failed again on retry: no new `true` until it succeeds.
        case keptFailing
        /// ADR 0082: Chromium's flag already reads as on (VoiceOver set it): not ours to set, nor to turn off.
        case alreadyOn
    }

    struct Held {
        var holders: Set<String>
        var lastObserved: Duration
    }

    private let backend: any AXFlagBackend
    private let records: any AXFlagRecords
    private let identity: @Sendable (Int32) -> AppIdentity?
    private let now: @Sendable () -> Duration
    private let isStopped: @Sendable () -> Bool
    /// Security pass MEDIUM: an assistive technology (VoiceOver) is on: Chromium's flag is left on (it needs
    /// it too); our `false` is skipped and the entry dropped.
    private let assistiveOn: @Sendable () -> Bool
    private let lock = NSLock()
    private var held: [LaunchKey: Held] = [:]
    private var kept: Set<LaunchKey> = []
    private var ticker: DispatchSourceTimer?
    public static let tickInterval: DispatchTimeInterval = .milliseconds(250)

    /// The idle rule's timer on `queue` (the observe queue), every 250 ms for the life of the client.
    public func startTicker(on queue: DispatchQueue) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + Self.tickInterval, repeating: Self.tickInterval)
        timer.setEventHandler { [weak self] in self?.tick() }
        lock.withLock { ticker = timer }
        timer.activate()
    }

    public init(
        backend: any AXFlagBackend, records: any AXFlagRecords,
        identity: @escaping @Sendable (Int32) -> AppIdentity?, now: @escaping @Sendable () -> Duration,
        isStopped: @escaping @Sendable () -> Bool, assistiveOn: @escaping @Sendable () -> Bool = { false }
    ) {
        self.assistiveOn = assistiveOn
        self.backend = backend
        self.records = records
        self.identity = identity
        self.now = now
        self.isStopped = isStopped
    }

    public var heldKeys: [LaunchKey] { lock.withLock { held.keys.sorted() } }
    public var keptKeys: [LaunchKey] { lock.withLock { kept.sorted() } }
    public func holds(_ key: LaunchKey) -> Bool { lock.withLock { held[key] != nil } }
    public func holders(_ key: LaunchKey) -> Set<String> { lock.withLock { held[key]?.holders ?? [] } }
    /// Entries in the record: held leases plus kept failures (the cap counts both).
    public var entryCount: Int { lock.withLock { held.count + kept.count } }

    /// `agent` observed `key`: it leaves every other lease (the last holder leaving sends the `false`) and
    /// refreshes this one if held.
    public func observed(agent: String, key: LaunchKey) {
        lock.withLock {
            let ended = leaveLocked(agent: agent) { $0 != key }
            if var lease = held[key] {
                lease.holders.insert(agent)
                lease.lastObserved = now()
                held[key] = lease
            }
            if ended { writeLocked() }
        }
    }

    /// `agent` targets `bundleID` (no walk yet): it leaves every lease of another bundle.
    public func observed(agent: String, bundleID: String) {
        lock.withLock {
            if leaveLocked(agent: agent, where: { !PrivateLatch.same($0.bundleID, bundleID) }) {
                writeLocked()
            }
        }
    }

    /// One `true` for `key`, recorded first. Already held → just adds the holder.
    public func acquire(_ key: LaunchKey, agent: String) -> Acquire {
        lock.withLock {
            if var lease = held[key] {
                lease.holders.insert(agent)
                lease.lastObserved = now()
                held[key] = lease
                return .held
            }
            guard !isStopped() else { return .stopped }
            if kept.contains(key) {  // security review MEDIUM: balance the old `true` before a new one
                kept.remove(key)
                falseLocked(key)
                if kept.contains(key) { return .keptFailing }
            }
            guard held.count + kept.count < Self.maxEntries else { return .capFull }
            if key.flag == .enhancedUserInterface, backend.isOn(key.flag, pid: key.pid) { return .alreadyOn }
            do {
                try records.write(Self.entries(held.keys, kept, plus: key))
            } catch {
                return .recordFailed
            }
            var result = backend.set(key.flag, pid: key.pid, on: true)
            // ADR 0082: Chrome may answer with an error and still turn its flag on: read it back
            if key.flag == .enhancedUserInterface, result != .ok, result != .maybeApplied,
                backend.isOn(key.flag, pid: key.pid)
            {
                result = .ok
            }
            switch result {
            case .ok, .maybeApplied:
                held[key] = Held(holders: [agent], lastObserved: now())
                if isStopped() {  // a stop landed during the set: undo it at once
                    unsetLocked(key)
                    writeLocked()
                    return .stopped
                }
                return .held
            case .untrusted, .unsupported, .failed:
                writeLocked()
                return .refused(result)
            }
        }
    }

    /// Ends the lease on `key` for every holder (the unresponsive verdict).
    public func release(_ key: LaunchKey) {
        lock.withLock {
            guard held[key] != nil else { return }
            unsetLocked(key)
            writeLocked()
        }
    }

    /// The idle rule: a lease nobody observed for `idleLimit` is released.
    public func tick() {
        lock.withLock {
            let current = now()
            let idle = held.filter { current - $0.value.lastObserved >= Self.idleLimit }.keys.sorted()
            for key in idle { unsetLocked(key) }
        }
    }

    /// Every stop and exit (`SessionGuard`'s after-release step): one `false` per held lease, then the kept
    /// failures, within `releaseBudget`. A `false` starts only while a whole call timeout still fits; what
    /// doesn't fit stays recorded for the next start. Idempotent. The budget starts before the lock is
    /// taken, so time spent waiting for an in-flight set counts (security review LOW).
    public func releaseAll(_ reason: StopReason) {
        let start = now()
        lock.withLock {
            let targets = held.keys.sorted() + kept.sorted()
            guard !targets.isEmpty else { return }
            for key in targets {
                guard now() - start + Self.callTimeout <= Self.releaseBudget else { break }
                if held[key] != nil {
                    unsetLocked(key)
                } else {
                    kept.remove(key)
                    falseLocked(key)
                }
            }
            for key in held.keys { kept.insert(key) }  // out of budget: the record keeps them
            held.removeAll()
            writeLocked()
        }
    }

    /// Removes `agent` from the leases `matching` selects; the last holder leaving unsets. True if any
    /// lease ended.
    private func leaveLocked(agent: String, where matching: (LaunchKey) -> Bool) -> Bool {
        var ended = false
        for (key, var lease) in held where matching(key) && lease.holders.contains(agent) {
            lease.holders.remove(agent)
            if lease.holders.isEmpty {
                unsetLocked(key)
                ended = true
            } else {
                held[key] = lease
            }
        }
        return ended
    }

    private func unsetLocked(_ key: LaunchKey) {
        held.removeValue(forKey: key)
        falseLocked(key)
    }

    /// The balancing `false`: no call for a launch that is gone; a definite failure is kept. The record is
    /// rewritten right after, so a kill between two `false`s never replays one that was already sent.
    private func falseLocked(_ key: LaunchKey) {
        defer { writeLocked() }
        guard key.matches(identity(key.pid)) else { return }
        if key.flag == .enhancedUserInterface, assistiveOn() { return }
        switch backend.set(key.flag, pid: key.pid, on: false) {
        case .ok, .maybeApplied, .unsupported: break
        case .untrusted, .failed: kept.insert(key)
        }
    }

    /// Rewrites the record with what is held and kept. A failed rewrite is retried by the next write.
    private func writeLocked() {
        try? records.write(Self.entries(held.keys, kept))
    }

    /// Held and kept launches, each once (a backstop: a launch is never both), sorted.
    static func entries(
        _ held: Dictionary<LaunchKey, Held>.Keys, _ kept: Set<LaunchKey>, plus extra: LaunchKey? = nil
    ) -> [LaunchKey] {
        var all = kept.union(held)
        if let extra { all.insert(extra) }
        return all.sorted()
    }
}
