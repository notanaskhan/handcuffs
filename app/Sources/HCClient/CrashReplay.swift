import Foundation
import HCInput

/// What one startup replay did (counts only: no pids, keycodes or bundle ids).
public struct ReplayReport: Equatable, Sendable {
    public var released = 0
    public var skipped = 0
    public var failed = 0
    /// Files refused whole (invalid, or not written by a Live session).
    public var rejected = 0
    /// Files left alone because their writer is still running.
    public var leftAlive = 0
    /// Files left in place by `--no-release-replay`.
    public var leftByFlag = 0
    /// Files of dead writers past the per-start file limit, left for a later start.
    public var leftForLater = 0
    /// Files whose entries were looked at (a released or skipped line is printed for them).
    public var replayed = 0

    public init() {}

    /// True when the replay touched or reported anything, so a line and an event record are due.
    public var isEmpty: Bool { replayed == 0 && rejected == 0 && leftByFlag == 0 && leftForLater == 0 }
}

/// Releases keys and buttons that an earlier client left held (F033, ADR 0011). Runs once at client start,
/// after the token is taken and before the bridge connects.
///
/// One bound for the whole start (security review MEDIUM, ADR 0011): at most `maxFiles` files of dead
/// writers are read (the rest stay for a later start, `leftForLater`; a live writer's file, judged from its
/// name before it is opened, takes no slot and is never read), at most `HeldLedger.capacity` entries are
/// released in total, and an (input, pid) already released from one file is not released again from
/// another (counted as skipped). Entries past the total are dropped and counted as skipped.
///
/// For every `held-input-<pid>-<start ms>.json` in the run dir (its name must match the writer inside):
/// - its writer still runs (that pid's start time equals the file's `start_ms`, or can't be read) → left
///   alone;
/// - invalid, or `mode` isn't `live` → deleted, one fixed line, nothing posted;
/// - otherwise each entry is released only when its pid runs now with the same bundle id and the same
///   launch time in ms (both known), into the process instance whose start was read before that match
///   (F064); anything else is skipped and counted. An entry whose pid's start can't be read stays in the
///   file for a later start (counted as failed). The kept entries go to a sealed
///   `HeldLedger.restoring(...)` and `releaseAll()`: ups only, last in first out, each retried once.
///   Entries that fail twice are written back to the same file under the same (dead) writer, so the next
///   start retries them; otherwise the file is deleted.
/// With `enabled` false (`--no-release-replay`) nothing is read, posted or removed.
public enum CrashReplay {
    public static let disabledEnvironmentKey = "HC_NO_RELEASE_REPLAY"
    /// The most files read per start.
    public static let maxFiles = 8

    /// What the whole replay has used of its one bound so far.
    struct Budget {
        var seen: Set<Slot> = []
        var left = HeldLedger.capacity
    }

    struct Slot: Hashable {
        var input: HeldInput
        var pid: Int32
    }

    public struct Context: Sendable {
        public var store: HeldInputStore
        /// F064: three-way (ADR 0039); `ProcessFacts.processStart(pid:)` in the client.
        public var processStart: @Sendable (Int32) -> ProcessStart
        public var identity: @Sendable (Int32) -> AppIdentity?
        public var sink: EventSink
        public var log: @Sendable (String) -> Void
        public var record: @Sendable (ReplayReport) -> Void

        public init(
            store: HeldInputStore, processStart: @escaping @Sendable (Int32) -> ProcessStart,
            identity: @escaping @Sendable (Int32) -> AppIdentity?, sink: EventSink,
            log: @escaping @Sendable (String) -> Void, record: @escaping @Sendable (ReplayReport) -> Void
        ) {
            self.store = store
            self.processStart = processStart
            self.identity = identity
            self.sink = sink
            self.log = log
            self.record = record
        }
    }

    /// The replay is on unless the environment has exactly `HC_NO_RELEASE_REPLAY=1`.
    public static func enabled(environment: [String: String]) -> Bool {
        environment[disabledEnvironmentKey] != "1"
    }

    @discardableResult
    public static func run(_ context: Context, enabled: Bool) -> ReplayReport {
        var report = ReplayReport()
        let names = context.store.names()
        if !enabled {
            report.leftByFlag = names.count
        } else {
            var budget = Budget()
            var slots = maxFiles
            for name in names {
                if let writer = HeldInputStore.writer(fromName: name),
                    mayRun(context.processStart(writer.pid), started: writer.startMs)
                {
                    report.leftAlive += 1  // a running client's own file: not ours to read or release
                    continue
                }
                guard slots > 0 else {
                    report.leftForLater += 1
                    continue
                }
                slots -= 1
                replay(name, context, &budget, &report)
            }
        }
        if !report.isEmpty {
            for line in lines(report) { context.log(line) }
            context.record(report)
        }
        return report
    }

    private static func replay(
        _ name: String, _ context: Context, _ budget: inout Budget, _ report: inout ReplayReport
    ) {
        let read = context.store.read(name)
        if case .missing = read { return }
        guard case .file(let contents) = read, contents.mode == HeldInputContents.live,
            HeldInputStore.name(writer: contents.writer) == name
        else {
            try? context.store.delete(name)
            report.rejected += 1
            return
        }
        if mayRun(context.processStart(contents.writer.pid), started: contents.writer.startMs) {
            report.leftAlive += 1
            return
        }
        report.replayed += 1
        // F064 (Rev 2 R3): each pid's process start is read once, before its identity, and stamps the
        // release; a start that can't be read keeps the record in the file for a later start (LOW b).
        var kept: [HeldInputContents.Record] = []
        var deferred: [HeldInputContents.Record] = []
        var starts: [Int32: ProcessStart] = [:]
        var stamps: [Int32: Int64] = [:]
        for record in contents.records {
            let pid = record.entry.pid
            let start = starts[pid] ?? context.processStart(pid)
            starts[pid] = start
            if start == .unknown {
                deferred.append(record)
                continue
            }
            guard case .started(let startMs) = start, let now = context.identity(pid),
                matches(recorded: record.identity, now: now), budget.left > 0,
                budget.seen.insert(Slot(input: record.entry.input, pid: pid)).inserted
            else { continue }
            budget.left -= 1
            kept.append(record)
            stamps[pid] = startMs
        }
        report.skipped += contents.records.count - kept.count - deferred.count
        report.failed += deferred.count
        let recorded = Dictionary(
            (kept + deferred).map { ($0.entry.pid, $0.identity) }, uniquingKeysWith: { first, _ in first })
        let journal = HeldInputJournal(
            store: context.store, writer: contents.writer, isLive: { true },
            identity: { recorded[$0] })
        let ledger = HeldLedger.restoring(
            kept.map(\.entry), stamps: stamps, processStart: context.processStart, sink: context.sink,
            journal: journal)
        let released = ledger.releaseAll()
        report.released += released.released.count
        report.failed += released.failed.count
        report.skipped += kept.count - released.released.count - released.failed.count
        // The leftovers and the unread records (or nothing: the file is deleted).
        try? journal.write(ledger.held + deferred.map(\.entry))
    }

    /// F064 (LOW a): a writer may still run when its start reads the same or can't be read at all; only a
    /// known different start (or no process) means it is gone.
    static func mayRun(_ start: ProcessStart, started: Int64) -> Bool {
        start == .started(started) || start == .unknown
    }

    /// Same app instance: same bundle id, and the launch time in ms known on both sides and equal.
    static func matches(recorded: AppIdentity, now: AppIdentity) -> Bool {
        guard let then = recorded.launchMs, let current = now.launchMs else { return false }
        return then == current && recorded.bundle == now.bundle
    }

    static func lines(_ report: ReplayReport) -> [String] {
        var lines: [String] = []
        if report.leftByFlag > 0 { lines.append(disabledLine) }
        if report.rejected > 0 { lines.append(rejectedLine) }
        if report.leftForLater > 0 { lines.append(leftForLaterLine(report.leftForLater)) }
        if report.replayed > 0 { lines.append(releasedLine(report.released)) }
        if report.skipped > 0 { lines.append(skippedLine(report.skipped)) }
        if report.failed > 0 { lines.append(failedLine(report.failed)) }
        return lines
    }

    public static let disabledLine =
        "hc-client: held keys from an earlier session were not released (--no-release-replay)"
    public static let rejectedLine = "hc-client: held-input file was invalid; nothing released"

    public static func leftForLaterLine(_ count: Int) -> String {
        "hc-client: \(count) held-input files left for a later start"
    }

    public static func releasedLine(_ count: Int) -> String {
        "hc-client: released \(count) held keys left by an earlier session"
    }

    public static func skippedLine(_ count: Int) -> String {
        "hc-client: skipped \(count) held keys from an earlier session (app quit or changed)"
    }

    public static func failedLine(_ count: Int) -> String {
        "hc-client: \(count) held keys from an earlier session could not be released"
    }
}
