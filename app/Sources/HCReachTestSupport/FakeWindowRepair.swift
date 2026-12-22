import Foundation
import HCReach

/// Scripted `WindowRepairBackend` for tests (reach-any): records every call in order; each step answers what it is
/// told and may run a scripted effect (e.g. the window appearing later on the fake timeline).
public final class FakeWindowRepair: WindowRepairBackend, @unchecked Sendable {
    public enum Call: Equatable, Sendable {
        case unhide(Int32, String)
        case unminimize(Int32)
        case reopen(Int32, String)
    }

    private let lock = NSLock()
    private var log: [Call] = []
    /// What each step returns (default true: the request was sent).
    public var answers: [WindowRepairStep: Bool] = [:]
    /// Runs after a step is logged, when it answered true.
    public var effects: [WindowRepairStep: () -> Void] = [:]

    public init() {}

    public var calls: [Call] { lock.withLock { log } }

    private func step(_ which: WindowRepairStep, _ call: Call) -> Bool {
        lock.withLock { log.append(call) }
        let sent = answers[which] ?? true
        if sent { effects[which]?() }
        return sent
    }

    public func unhideApp(pid: Int32, bundleID: String) -> Bool { step(.unhide, .unhide(pid, bundleID)) }

    public func unminimize(pid: Int32) -> Bool { step(.unminimize, .unminimize(pid)) }

    public func reopen(pid: Int32, bundleID: String) -> Bool { step(.reopen, .reopen(pid, bundleID)) }
}
