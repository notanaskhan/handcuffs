import Foundation

/// Every key, modifier and mouse button the client holds down, per pid, released on stop (F032).
///
/// - Every down goes through `down`, which records **before** it posts, with the lock held across
///   both, so a stop can never run between them. A failed post keeps the entry: a spare key-up is
///   harmless, a missing one leaves a key stuck.
/// - `releaseAll()` seals the ledger (every later `down` is `.sealed`; nothing unseals it, a new
///   session builds a new ledger), then posts one up per entry in reverse down order, each to the
///   pid it was pressed on. Failed ups are retried once; ups that fail twice stay held and a later
///   `releaseAll()` retries them. A second call after a full release posts nothing.
/// - `isStopped` (HCClient passes the HCStop latch) seals downs from the moment the stop latch is
///   set, before the release runs.
/// - Thread-safe (one lock). The lock is held only around record + post; callbacks never run under it.
public final class HeldLedger: @unchecked Sendable {
    private struct Slot: Hashable {
        var input: HeldInput
        var pid: Int32
    }

    private let sink: EventSink
    private let clock: @Sendable () -> TimeInterval
    private let isStopped: @Sendable () -> Bool
    private let lock = NSLock()
    private var entries: [HeldEntry] = []
    private var sealed = false

    public init(
        sink: EventSink,
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        isStopped: @escaping @Sendable () -> Bool = { false }
    ) {
        self.sink = sink
        self.clock = clock
        self.isStopped = isStopped
    }

    /// A snapshot in down order.
    public var held: [HeldEntry] { lock.withLock { entries } }

    /// Records, then posts, a down. A repeat down keeps one entry (a button's point is updated).
    @discardableResult
    public func down(_ input: HeldInput, pid: Int32, agent: String, at location: InputPoint? = nil)
        -> PostResult
    {
        guard input.isValid else { return .invalid }
        return lock.withLock {
            guard !sealed, !isStopped() else { return .sealed }
            let point = Self.isButton(input) ? location : nil
            if let index = index(of: Slot(input: input, pid: pid)) {
                if point != nil { entries[index].location = point }
            } else {
                entries.append(HeldEntry(input: input, pid: pid, agent: agent, location: point))
            }
            let event = InputEvent(
                input: input, down: true, flags: modifiers(for: pid), location: point, pid: pid)
            return attempt(event) ? .posted : .failed
        }
    }

    /// Posts an up and, if it posted, removes the entry. Allowed after the seal (it is a release).
    /// An up for an input that is not held is still posted.
    @discardableResult
    public func up(_ input: HeldInput, pid: Int32, agent: String, at location: InputPoint? = nil)
        -> PostResult
    {
        guard input.isValid else { return .invalid }
        return lock.withLock {
            let index = index(of: Slot(input: input, pid: pid))
            let point = Self.isButton(input) ? (index.flatMap { entries[$0].location } ?? location) : nil
            return releaseLocked(input: input, pid: pid, location: point) ? .posted : .failed
        }
    }

    /// Seals the ledger and releases everything held, last in first out. See the type docs.
    @discardableResult
    public func releaseAll() -> ReleaseReport {
        lock.withLock {
            sealed = true
            let start = clock()
            var released: [HeldEntry] = []
            var retry: [HeldEntry] = []
            for entry in entries.reversed() {
                if releaseLocked(entry) { released.append(entry) } else { retry.append(entry) }
            }
            var failed: [HeldEntry] = []
            for entry in retry {
                if releaseLocked(entry) { released.append(entry) } else { failed.append(entry) }
            }
            return ReleaseReport(released: released, failed: failed, elapsed: clock() - start)
        }
    }

    // MARK: - Under the lock

    private func releaseLocked(_ entry: HeldEntry) -> Bool {
        releaseLocked(input: entry.input, pid: entry.pid, location: entry.location)
    }

    /// Posts the up with the modifiers still held for `pid` once this one is up; removes on success.
    private func releaseLocked(input: HeldInput, pid: Int32, location: InputPoint?) -> Bool {
        var flags = modifiers(for: pid)
        if case .modifier(let modifier) = input { flags.remove(modifier) }
        let event = InputEvent(input: input, down: false, flags: flags, location: location, pid: pid)
        guard attempt(event) else { return false }
        if let index = index(of: Slot(input: input, pid: pid)) { entries.remove(at: index) }
        return true
    }

    private func attempt(_ event: InputEvent) -> Bool {
        do {
            try sink.post(event)
            return true
        } catch {
            return false
        }
    }

    private func index(of slot: Slot) -> Int? {
        entries.firstIndex { $0.input == slot.input && $0.pid == slot.pid }
    }

    private func modifiers(for pid: Int32) -> Set<Modifier> {
        Set(
            entries.compactMap { entry in
                guard entry.pid == pid, case .modifier(let modifier) = entry.input else { return nil }
                return modifier
            })
    }

    private static func isButton(_ input: HeldInput) -> Bool {
        if case .button = input { return true }
        return false
    }
}
