import Foundation

/// Every key, modifier and mouse button the client holds down, per pid, released on stop (F032).
///
/// - Every down goes through `down`, which records **before** it posts, with the lock held across
///   both, so a stop can never run between them. A failed post keeps the entry: a spare key-up is
///   harmless, a missing one leaves a key stuck.
/// - `releaseAll()` seals the ledger (nothing unseals it; a new session builds a new ledger), then
///   posts one up per entry in reverse down order, each to the pid it was pressed on. Failed ups are
///   retried once; ups that fail twice stay held and a later `releaseAll()` retries them. A second
///   call after a full release posts nothing.
/// - Once sealed, or once `isStopped()` is true (HCClient passes the HCStop latch, so this holds from
///   the moment the latch is set, before the release runs): every `down` is `.sealed`, and `up` only
///   releases an entry the ledger holds, at its recorded point; anything else is `.sealed`.
/// - Stuck modifiers: an entry whose last post (down or up) failed is stuck. While a modifier on a pid is
///   stuck, key and button downs to that pid are refused with `.stuck` (the app may still see the modifier
///   held, so `q` could land as Cmd+Q). Modifier downs are not blocked. A post for the entry clears it.
/// - Limits: at most `capacity` entries; a new down when full is `.full`. Keys are 0...127 minus
///   the modifier codes (`HeldInput.isValid`). A button needs a point: a button down without one, or
///   an up for a button that isn't held and has no point, is `.invalid` before anything is recorded.
/// - Journal (F033): a new down is written to the `LedgerJournal` after it is recorded and before it is
///   posted. If the write fails the entry is dropped and the down is `.unjournaled`, with nothing posted.
///   After a successful up, and after a `releaseAll()` that released anything, the journal is rewritten
///   with what is still held (a failed rewrite is reported, never fatal: a stale entry only costs a
///   spare up at the next start).
/// - `restoring(_:)` builds an already-sealed ledger over journal entries: it can only release them.
/// - Process identity (F064, ADR 0039): every entry records its pid's process start (`processStart`, read
///   once per pid per call). An up goes only to that process instance: entries of a process that is gone
///   (another start, or no process) are dropped without an up (`.gone`, `ReleaseReport.skipped`) and never
///   count for flags or the stuck rule. A start that can't be read (`.unknown`) still gets its up; a down
///   needs a known start.
/// - Thread-safe with one `NSLock`, held across the whole of `down`, `up` and `releaseAll`, including
///   the sink posts, the journal writes and the `isStopped`, `processStart` and `clock` calls. NSLock is not recursive: a
///   sink, journal, `isStopped`, `processStart` or `clock` must never call back into this ledger, or it
///   deadlocks.
public final class HeldLedger: @unchecked Sendable {
    /// The most entries the ledger holds.
    public static let capacity = 64
    /// keystroke-typing (F184): the most UTF-16 units one key event carries. Apple's page for
    /// `CGEvent.keyboardSetUnicodeString(stringLength:unicodeString:)` (macOS 10.4+, checked 2026-12-22) states
    /// no limit; events longer than 20 units are widely reported cut, so the ledger never posts more. The typing
    /// executor's read-back catches anything an app drops anyway.
    public static let maxUnicodeUnits = 20

    private struct Slot: Hashable {
        var input: HeldInput
        var pid: Int32
    }

    let sink: EventSink
    private let processStart: @Sendable (Int32) -> ProcessStart
    private let clock: @Sendable () -> TimeInterval
    let isStopped: @Sendable () -> Bool
    private let journal: LedgerJournal
    let lock = NSLock()
    private var entries: [HeldEntry] = []
    private var stuck: Set<Slot> = []
    private var sealed = false
    var isSealed: Bool { sealed }  // fix-actions: read under the lock (HeldLedger+Chords)
    var chorded: Set<Modifier> = []  // fix-actions: the modifiers of chords posted (HeldLedger+Chords)

    public init(
        sink: EventSink, processStart: @escaping @Sendable (Int32) -> ProcessStart,
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        isStopped: @escaping @Sendable () -> Bool = { false },
        journal: LedgerJournal = NoJournal()
    ) {
        self.sink = sink
        self.processStart = processStart
        self.clock = clock
        self.isStopped = isStopped
        self.journal = journal
    }

    /// A sealed ledger holding `entries` (in down order), posting nothing. Invalid entries (bad input, a
    /// button without a point), repeats and anything past `capacity` are dropped. It can only release.
    /// F064: each entry takes its pid's start from `stamps` (read by the caller before it matched the app);
    /// an entry whose pid has no stamp is dropped. `releaseAll` compares the stamp with a fresh read.
    public static func restoring(
        _ entries: [HeldEntry], stamps: [Int32: Int64],
        processStart: @escaping @Sendable (Int32) -> ProcessStart,
        sink: EventSink, journal: LedgerJournal = NoJournal(),
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
    ) -> HeldLedger {
        let ledger = HeldLedger(sink: sink, processStart: processStart, clock: clock, journal: journal)
        ledger.lock.withLock {
            ledger.sealed = true
            for entry in entries where ledger.entries.count < capacity {
                guard entry.input.isValid, !isButton(entry.input) || entry.location != nil,
                    ledger.index(of: Slot(input: entry.input, pid: entry.pid)) == nil
                else { continue }
                guard let stamp = stamps[entry.pid] else { continue }
                var kept = entry
                kept.startMs = stamp
                if !isButton(entry.input) { kept.location = nil }
                ledger.entries.append(kept)
            }
        }
        return ledger
    }

    #if DEBUG
        /// Test seam (F064 R1): holds `entry` exactly as given, posting nothing. Debug builds only, never
        /// called from app sources (scan).
        func insertForTesting(_ entry: HeldEntry) {
            lock.withLock { entries.append(entry) }
        }
    #endif

    /// A snapshot in down order.
    public var held: [HeldEntry] { lock.withLock { entries } }

    /// Records, then posts, a down. A repeat down keeps one entry (a button's point is updated).
    /// F064: the pid's process start is read once; stale entries for the pid (another process) are dropped
    /// without an up first. Without a known start, or with a start other than `expecting` (the start of an
    /// earlier down of the same combo), the down is `.gone` and nothing is recorded or posted.
    @discardableResult
    public func down(
        _ input: HeldInput, pid: Int32, agent: String, at location: InputPoint? = nil, expecting: Int64? = nil
    ) -> PostResult {
        var started: Int64?
        return down(input, pid: pid, agent: agent, at: location, expecting: expecting, started: &started)
    }

    /// `down`, also reporting the process start this call recorded the entry under: set for `.posted` and
    /// `.failed` (the entry is held, its up is owed), nil for every outcome that holds nothing. A caller pins
    /// exactly this value, never a later `held` snapshot (F064 security review a).
    @discardableResult
    public func down(
        _ input: HeldInput, pid: Int32, agent: String, at location: InputPoint? = nil,
        expecting: Int64? = nil, text: [UInt16] = [], clickState: Int = 0,
        started: inout Int64?
    ) -> PostResult {
        started = nil
        guard input.isValid, !Self.isButton(input) || location != nil, Self.carries(text, input) else {
            return .invalid
        }
        let (result, stamp) = lock.withLock { () -> (PostResult, Int64?) in
            guard !sealed, !isStopped() else { return (.sealed, nil) }
            let now = processStart(pid)
            if !purge(pid, now).isEmpty { _ = persist() }
            guard case .started(let startMs) = now, expecting.map({ $0 == startMs }) ?? true else {
                return (.gone, nil)
            }
            let result = recordAndPost(
                input, pid: pid, agent: agent, location: location, startMs: startMs, text: text,
                clickState: clickState)
            return (result, result == .posted || result == .failed ? startMs : nil)
        }
        started = stamp
        return result
    }

    /// Under the lock, after the identity checks: the F032/F033 record-then-post of one down.
    private func recordAndPost(
        _ input: HeldInput, pid: Int32, agent: String, location: InputPoint?, startMs: Int64, text: [UInt16],
        clickState: Int = 0
    ) -> PostResult {
        let slot = Slot(input: input, pid: pid)
        let existing = index(of: slot)
        if existing == nil, entries.count >= Self.capacity { return .full }
        if !Self.isModifier(input), hasStuckModifier(pid) { return .stuck }
        let point = Self.isButton(input) ? location : nil
        if let existing {
            if let point, entries[existing].location != point {
                // A moved button: the journal must hold the point its up will go to.
                let before = entries[existing].location
                entries[existing].location = point
                guard persist() else {
                    entries[existing].location = before
                    return .unjournaled
                }
            }
        } else {
            entries.append(
                HeldEntry(input: input, pid: pid, agent: agent, location: point, startMs: startMs))
            do {
                try journal.write(entries)
            } catch {
                entries.removeLast()
                return .unjournaled
            }
        }
        let event = InputEvent(
            input: input, down: true, flags: modifiers(for: pid), location: point, pid: pid, text: text,
            clickState: clickState)
        let posted = attempt(event)
        mark(slot, stuck: !posted)
        return posted ? .posted : .failed
    }

    /// Posts an up and, if it posted, removes the entry. Before the seal, an up for an input that is
    /// not held is still posted. After the seal (or the stop latch), only held entries are released.
    /// F064 (ADR 0039): a held entry whose process is gone (another start, or no process) or that has no
    /// recorded start is removed without posting: `.gone`. A start that can't be read still posts. An up for
    /// an input that isn't held is `.gone` when the pid's start isn't `expecting`.
    @discardableResult
    public func up(
        _ input: HeldInput, pid: Int32, agent: String, at location: InputPoint? = nil,
        expecting: Int64? = nil,
        text: [UInt16] = [], clickState: Int = 0
    ) -> PostResult {
        guard input.isValid, Self.carries(text, input) else { return .invalid }
        return lock.withLock {
            let slot = Slot(input: input, pid: pid)
            let now = processStart(pid)
            let wasHeld = index(of: slot) != nil
            if !purge(pid, now).isEmpty { _ = persist() }
            let held = index(of: slot)
            if wasHeld, held == nil { return .gone }
            if let index = held, entries[index].startMs == nil {  // never posted on trust (R1)
                entries.remove(at: index)
                mark(slot, stuck: false)
                _ = persist()
                return .gone
            }
            if sealed || isStopped(), held == nil { return .sealed }
            if held == nil, let expecting, now != .started(expecting), now != .unknown { return .gone }
            // R3: a live up goes to the caller's point (a drag's end); once stopped, to the recorded one
            let at = held.flatMap { entries[$0].location }
            let point = Self.isButton(input) ? (sealed || isStopped() ? at ?? location : location ?? at) : nil
            if Self.isButton(input), point == nil { return .invalid }
            guard releaseLocked(input: input, pid: pid, location: point, text: text, clickState: clickState)
            else { return .failed }
            if held != nil { _ = persist() }
            return .posted
        }
    }

    /// One whole media key (ADR 0078) at the HID tap, nothing recorded (down and up in one sink call); refused
    /// after a stop or with a modifier stuck on `pid`, like a down. Chords: HeldLedger+Chords.
    public func media(_ key: MediaKey, pid: Int32) -> PostResult { whole(pid) { try sink.postMedia(key) } }
    func whole(_ pid: Int32, _ post: () throws -> Void) -> PostResult {
        lock.withLock {
            guard !sealed, !isStopped() else { return .sealed }
            if hasStuckModifier(pid) { return .stuck }
            return (try? post()) != nil ? .posted : .failed
        }
    }

    /// vision-core: one pointer motion (move, drag step, scroll) with the modifiers held for `pid`. Nothing is
    /// recorded (nothing stays down); refused `.sealed` once stopped, like a down.
    @discardableResult
    public func motion(_ kind: MotionEvent.Kind, at location: InputPoint, pid: Int32) -> PostResult {
        guard location.x.isFinite, location.y.isFinite else { return .invalid }
        return lock.withLock {
            guard !sealed, !isStopped() else { return .sealed }
            if hasStuckModifier(pid) { return .stuck }
            do {
                try sink.postMotion(MotionEvent(kind: kind, location: location, flags: modifiers(for: pid)))
                return .posted
            } catch {
                return .failed
            }
        }
    }

    /// Seals the ledger and releases everything held, last in first out. See the type docs.
    @discardableResult
    public func releaseAll() -> ReleaseReport {
        lock.withLock {
            sealed = true
            return releaseLocked { _ in true }
        }
    }

    /// F185 (ADR 0051): a task of `agent` was replaced. Releases only that agent's entries, last in first out,
    /// under the same rules as `releaseAll` (process identity, one retry, the journal rewrite), and **never
    /// seals**: Live goes on, and the next task's downs still post. Other agents' entries stay held.
    @discardableResult
    public func release(agent: String) -> ReleaseReport {
        let key = Array(agent.utf8)
        return lock.withLock { releaseLocked { Array($0.agent.utf8) == key } }
    }

    // MARK: - Under the lock

    /// The release of every entry `selected` picks (see `releaseAll`). Never seals.
    private func releaseLocked(_ selected: (HeldEntry) -> Bool) -> ReleaseReport {
        let start = clock()
        var skipped: [HeldEntry] = []
        var pids: [Int32] = []
        for entry in entries where selected(entry) && !pids.contains(entry.pid) { pids.append(entry.pid) }
        for pid in pids { skipped += purge(pid, processStart(pid)) }
        let unstamped = entries.filter { $0.startMs == nil && selected($0) }
        entries.removeAll { $0.startMs == nil && selected($0) }
        for entry in unstamped { mark(Slot(input: entry.input, pid: entry.pid), stuck: false) }
        skipped += unstamped
        var released: [HeldEntry] = []
        var retry: [HeldEntry] = []
        for entry in entries.reversed() where selected(entry) {
            if releaseLocked(entry) { released.append(entry) } else { retry.append(entry) }
        }
        var failed: [HeldEntry] = []
        for entry in retry {
            if releaseLocked(entry) { released.append(entry) } else { failed.append(entry) }
        }
        let journalFailed = released.isEmpty && skipped.isEmpty ? false : !persist()
        return ReleaseReport(
            released: released, failed: failed, elapsed: clock() - start, journalFailed: journalFailed,
            skipped: skipped)
    }

    /// F064: removes, without an up, every entry for `pid` that belongs to another process instance (a
    /// different start, or no process now), clearing its stuck mark. A start that can't be read removes nothing.
    private func purge(_ pid: Int32, _ now: ProcessStart) -> [HeldEntry] {
        let stale: (HeldEntry) -> Bool
        switch now {
        case .started(let ms): stale = { $0.pid == pid && $0.startMs != ms }
        case .noProcess: stale = { $0.pid == pid }
        case .unknown: return []
        }
        let removed = entries.filter(stale)
        guard !removed.isEmpty else { return [] }
        entries.removeAll(where: stale)
        for entry in removed { mark(Slot(input: entry.input, pid: entry.pid), stuck: false) }
        return removed
    }

    /// Rewrites the journal with what is held now. False when the write failed.
    private func persist() -> Bool {
        do {
            try journal.write(entries)
            return true
        } catch {
            return false
        }
    }

    private func releaseLocked(_ entry: HeldEntry) -> Bool {
        releaseLocked(input: entry.input, pid: entry.pid, location: entry.location)
    }

    /// Posts the up with the modifiers still held for `pid` once this one is up; removes on success,
    /// marks the entry stuck on failure.
    private func releaseLocked(
        input: HeldInput, pid: Int32, location: InputPoint?, text: [UInt16] = [], clickState: Int = 0
    ) -> Bool {
        var flags = modifiers(for: pid)
        if case .modifier(let modifier) = input { flags.remove(modifier) }
        let event = InputEvent(
            input: input, down: false, flags: flags, location: location, pid: pid, text: text,
            clickState: clickState)
        let slot = Slot(input: input, pid: pid)
        guard attempt(event) else {
            if index(of: slot) != nil { mark(slot, stuck: true) }
            return false
        }
        if let index = index(of: slot) { entries.remove(at: index) }
        mark(slot, stuck: false)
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

    private func mark(_ slot: Slot, stuck isStuck: Bool) {
        if isStuck { stuck.insert(slot) } else { stuck.remove(slot) }
    }

    private func hasStuckModifier(_ pid: Int32) -> Bool {
        stuck.contains { $0.pid == pid && Self.isModifier($0.input) }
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

    /// A Unicode string rides only on a key, and is at most `maxUnicodeUnits` long.
    private static func carries(_ text: [UInt16], _ input: HeldInput) -> Bool {
        guard !text.isEmpty else { return true }
        guard case .key = input else { return false }
        return text.count <= maxUnicodeUnits
    }

    private static func isButton(_ input: HeldInput) -> Bool {
        if case .button = input { return true }
        return false
    }

    private static func isModifier(_ input: HeldInput) -> Bool {
        if case .modifier = input { return true }
        return false
    }
}
