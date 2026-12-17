import Foundation
import HCReach

/// Scripted `ActivationBackend` for tests (F052): no AppKit, no window server, no TCC. The frontmost app is a
/// timeline on a `ManualReachClock`; an activation that "lands" schedules its pid as frontmost after a delay.
/// Records every call.
public final class FakeActivator: ActivationBackend, @unchecked Sendable {
    public enum Call: Equatable, Sendable {
        case frontmost
        case facts(Int32)
        case activate(Int32, from: Int32)
        case probe(Int32, from: Int32, ActivationRung)
        case report
        case isFrontmost(Int32)
    }

    private let lock = NSLock()
    private let clock: ManualReachClock
    /// (time, frontmost pid). The entry with the latest time at or before now wins; for equal times, the one
    /// scheduled last.
    private var timeline: [(at: Duration, pid: Int32?)]
    private var log: [Call] = []

    /// Facts per pid; a pid with no entry has no facts (not running).
    public var apps: [Int32: ActivationFacts]
    /// What `activate(pid:from:)` returns, per target pid (default `.plain`, the primary rung).
    public var ladder: [Int32: ActivationRung] = [:]
    /// Delay after an accepted `activate(pid:from:)` until that pid is frontmost; no entry = never lands.
    public var landing: [Int32: Duration] = [:]
    /// What `probe(pid:from:rung:)` returns per rung (default true).
    public var probeReturns: [ActivationRung: Bool] = [:]
    /// Delay after a `probe` call of that rung until the target is frontmost; no entry = never lands. Lands
    /// whatever the call returned (the system may act on a request it reported as refused).
    public var probeLanding: [ActivationRung: Duration] = [:]
    /// The `report()` sources besides AX; nil means "same as AX".
    public var workspaceFront: Int32??
    public var windowFront: Int32??
    /// Runs inside `activate(pid:from:)`, after it is logged and before it returns (e.g. a stop or an abort
    /// landing during the call).
    public var onActivate: ((Int32) -> Void)?
    /// Answers for the next `frontmost()` calls, used first and in order (a failed or odd read), before the
    /// timeline. `.some(nil)` is an unknown read.
    public var nextReads: [Int32?] = []
    /// Rev 7: the system-wide read (`frontmost()`) answers unknown, as in the live Stage Manager run.
    public var systemWideUnknown = false
    /// Rev 7: the per-app `AXFrontmost` reads (`isFrontmost`) answer unknown.
    public var perAppUnknown = false
    /// F053: what an app answers about itself (`isFrontmost`), whatever the timeline says (an app can lie).
    public var appSays: [Int32: Bool?] = [:]
    /// F053: each frontmost read (system-wide or per-app) costs this much fake time (a read at its timeout).
    public var readCost: Duration = .zero

    public init(clock: ManualReachClock, front: Int32?, apps: [ActivationFacts]) {
        self.clock = clock
        self.timeline = [(.zero, front)]
        self.apps = Dictionary(uniqueKeysWithValues: apps.map { ($0.pid, $0) })
    }

    /// Makes `pid` frontmost at `at` (absolute fake time).
    public func schedule(front pid: Int32?, at: Duration) {
        lock.withLock { timeline.append((at, pid)) }
    }

    public var calls: [Call] { lock.withLock { log } }

    public var activateCalls: [Call] {
        calls.filter {
            if case .activate = $0 { return true }
            return false
        }
    }

    public var probeCalls: [Call] {
        calls.filter {
            if case .probe = $0 { return true }
            return false
        }
    }

    private func current() -> Int32? {
        let now = clock.elapsed
        return lock.withLock {
            timeline.enumerated().filter { $0.element.at <= now }
                .max { ($0.element.at, $0.offset) < ($1.element.at, $1.offset) }?.element.pid
        }
    }

    private func spend() {
        let cost = lock.withLock { readCost }
        if cost > .zero { clock.advance(by: cost) }
    }

    private func record(_ call: Call) {
        lock.withLock { log.append(call) }
    }

    public func frontmost() -> Int32? {
        record(.frontmost)
        spend()
        let scripted: Int32?? = lock.withLock { nextReads.isEmpty ? nil : .some(nextReads.removeFirst()) }
        if let scripted { return scripted }
        if lock.withLock({ systemWideUnknown }) { return nil }
        return current()
    }

    public func isFrontmost(pid: Int32) -> Bool? {
        record(.isFrontmost(pid))
        spend()
        if lock.withLock({ perAppUnknown }) { return nil }
        if let said = lock.withLock({ appSays[pid] }) { return said }
        guard lock.withLock({ apps[pid] }) != nil else { return nil }
        return current() == pid
    }

    public func facts(pid: Int32) -> ActivationFacts? {
        record(.facts(pid))
        return lock.withLock { apps[pid] }
    }

    public func activate(pid: Int32, from source: Int32) -> ActivationRung {
        record(.activate(pid, from: source))
        let rung = lock.withLock { ladder[pid] ?? .plain }
        if rung != .denied, let delay = lock.withLock({ landing[pid] }) {
            schedule(front: pid, at: clock.elapsed + delay)
        }
        onActivate?(pid)
        return rung
    }

    public func probe(pid: Int32, from source: Int32, rung: ActivationRung) -> Bool {
        record(.probe(pid, from: source, rung))
        if let delay = lock.withLock({ probeLanding[rung] }) {
            schedule(front: pid, at: clock.elapsed + delay)
        }
        return lock.withLock { probeReturns[rung] ?? true }
    }

    public func report() -> FrontmostReport {
        record(.report)
        let ax = current()
        let (workspace, window) = lock.withLock { (workspaceFront, windowFront) }
        return FrontmostReport(ax: ax, workspace: workspace ?? ax, window: window ?? ax)
    }
}
