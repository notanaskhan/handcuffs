import Foundation
import HCAccess

/// An `AXFlagBackend` for tests (F065): records every write in order, returns scripted results, and runs
/// `onSet` after each write so a test can grow a fake tree or advance a fake clock. No AX, no TCC.
public final class FakeAXFlagBackend: AXFlagBackend, @unchecked Sendable {
    public struct Write: Hashable, Sendable {
        public let pid: Int32
        public let on: Bool

        public init(pid: Int32, on: Bool) {
            self.pid = pid
            self.on = on
        }
    }

    private let lock = NSLock()
    private var log: [Write] = []
    private var trustChecks = 0
    private var trustedValue = true
    private var scripted: [Write: [AXFlagResult]] = [:]
    private var hook: (@Sendable (Write) -> Void)?

    public init(trusted: Bool = true) {
        trustedValue = trusted
    }

    public var trusted: Bool {
        get { lock.withLock { trustedValue } }
        set { lock.withLock { trustedValue = newValue } }
    }

    /// Runs after each write is logged, outside the lock.
    public var onSet: (@Sendable (Write) -> Void)? {
        get { lock.withLock { hook } }
        set { lock.withLock { hook = newValue } }
    }

    /// The next writes of `on` to `pid` return these results in order; then `.ok`.
    public func script(pid: Int32, on: Bool, _ results: [AXFlagResult]) {
        lock.withLock { scripted[Write(pid: pid, on: on), default: []].append(contentsOf: results) }
    }

    public func isTrusted() -> Bool {
        lock.withLock {
            trustChecks += 1
            return trustedValue
        }
    }

    public func setManualAccessibility(pid: Int32, on: Bool) -> AXFlagResult {
        let write = Write(pid: pid, on: on)
        let (result, after) = lock.withLock { () -> (AXFlagResult, (@Sendable (Write) -> Void)?) in
            log.append(write)
            var queue = scripted[write] ?? []
            let result = queue.isEmpty ? AXFlagResult.ok : queue.removeFirst()
            scripted[write] = queue
            return (result, hook)
        }
        after?(write)
        return result
    }

    public var writes: [Write] { lock.withLock { log } }
    public var trusts: Int { lock.withLock { trustChecks } }
    public func trues(_ pid: Int32? = nil) -> Int {
        writes.filter { $0.on && (pid == nil || $0.pid == pid) }.count
    }
    public func falses(_ pid: Int32? = nil) -> Int {
        writes.filter { !$0.on && (pid == nil || $0.pid == pid) }.count
    }

    /// Every pid got exactly as many `false`s as `true`s, and no `false` came before its `true`.
    public var balanced: Bool {
        var open: [Int32: Int] = [:]
        for write in writes {
            open[write.pid, default: 0] += write.on ? 1 : -1
            if open[write.pid, default: 0] < 0 { return false }
        }
        return open.values.allSatisfy { $0 == 0 }
    }
}
