import Foundation
import HCInput

/// F064: a scripted process-start source for `HeldLedger`. Every pid reads `fallback` (a running process
/// started at `defaultStart`) unless set. Reads are logged, and a hook can change the answer mid-test.
public final class FakeProcessStarts: @unchecked Sendable {
    public static let defaultStart: Int64 = 1_700_000_000_000
    /// For ledgers whose tests don't care about process identity: every pid runs, started at `defaultStart`.
    public static let alwaysRunning: @Sendable (Int32) -> ProcessStart = { _ in .started(defaultStart) }

    private let lock = NSLock()
    private var starts: [Int32: ProcessStart] = [:]
    private var fallbackValue: ProcessStart = .started(defaultStart)
    private var log: [Int32] = []
    private var onRead: (@Sendable (Int32) -> Void)?

    public init() {}

    public func set(_ pid: Int32, _ start: ProcessStart) { lock.withLock { starts[pid] = start } }

    public var fallback: ProcessStart {
        get { lock.withLock { fallbackValue } }
        set { lock.withLock { fallbackValue = newValue } }
    }

    /// Runs first on every read (outside the fake's lock), e.g. to reuse a pid mid-call.
    public func hook(_ run: (@Sendable (Int32) -> Void)?) { lock.withLock { onRead = run } }

    /// Every pid read so far, in order.
    public var reads: [Int32] { lock.withLock { log } }

    public func read(_ pid: Int32) -> ProcessStart {
        let run = lock.withLock { onRead }
        run?(pid)
        return lock.withLock {
            log.append(pid)
            return starts[pid] ?? fallbackValue
        }
    }

    public var source: @Sendable (Int32) -> ProcessStart { { [self] in read($0) } }
}
