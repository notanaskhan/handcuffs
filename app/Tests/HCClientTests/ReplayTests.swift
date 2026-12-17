import Darwin
import Foundation
import HCInput
import HCInputTestSupport
import HCStop
import Testing

@testable import HCClient

/// F033 test step 3 and contract Rev 2/Rev 3: the startup replay releases what an earlier client left held,
/// under the human-approved constraints (ADR 0011). FakeEventSink, fake identity and process start only.
@Suite(.serialized) struct ReplayTests {
    static let app = AppIdentity(bundle: "com.example.Sample", launchMs: 1_734_000_000_123)
    static let deadWriter = HeldInputContents.Writer(pid: 31337, startMs: 42)

    /// A replay context over `dir` with a fresh sink; `alive` maps writer pids to their start ms now.
    final class Replay: @unchecked Sendable {
        let dir: TempDir
        let sink = FakeEventSink()
        let lines = Ledgerbook()
        let records = Ledgerbook()
        var alive: [Int32: Int64] = [:]
        var running: [Int32: AppIdentity] = [4242: ReplayTests.app]
        /// F064: app pids' process starts (default: a running app's start, `.noProcess` when not running).
        let starts = FakeProcessStarts()
        /// F064: runs inside each identity read (e.g. to reuse a pid between the start and identity reads).
        var onIdentity: (@Sendable (Int32) -> Void)?

        init(_ dir: TempDir) {
            self.dir = dir
        }

        var store: HeldInputStore { HeldInputStore(directory: dir.path) }

        @discardableResult
        func run(enabled: Bool = true) -> ReplayReport {
            let (alive, running, lines, records) = (alive, running, lines, records)
            let (starts, onIdentity) = (starts, onIdentity)
            return CrashReplay.run(
                CrashReplay.Context(
                    store: store,
                    processStart: { pid in
                        if let ms = alive[pid] { return .started(ms) }
                        let read = starts.read(pid)
                        return running[pid] == nil && read == starts.fallback ? .noProcess : read
                    },
                    identity: { pid in
                        onIdentity?(pid)
                        return running[pid]
                    }, sink: sink,
                    log: { lines.add($0) },
                    record: { records.add(ClientEventLog.line($0, tsNs: 1)) }),
                enabled: enabled)
        }
    }

    /// Writes a held-input file the way a Live session's journal does.
    static func leave(
        _ entries: [HeldEntry], in dir: TempDir, writer: HeldInputContents.Writer = deadWriter,
        identity: AppIdentity = app
    ) throws {
        let journal = HeldInputJournal(
            store: HeldInputStore(directory: dir.path), writer: writer,
            isLive: { true }, identity: { _ in identity })
        try journal.write(entries)
    }

    static let cmd = HeldEntry(input: .modifier(.command), pid: 4242, agent: testAgent)
    static let shift = HeldEntry(input: .modifier(.shift), pid: 4242, agent: testAgent)

    // MARK: - Test step 3

    @Test func aCrashedLedgerWithCmdIsReleasedAtTheNextStartThenTheFileIsDeleted() throws {
        let dir = TempDir()
        do {  // the "crash": a Live ledger journals cmd and is dropped without a release
            let journal = HeldInputJournal(
                store: HeldInputStore(directory: dir.path),
                writer: Self.deadWriter, isLive: { true }, identity: { _ in Self.app })
            let ledger = HeldLedger(
                sink: FakeEventSink(), processStart: FakeProcessStarts.alwaysRunning, journal: journal)
            #expect(ledger.down(.modifier(.command), pid: 4242, agent: testAgent) == .posted)
        }
        #expect(dir.names == ["held-input-31337-42.json"])
        let replay = Replay(dir)
        let report = replay.run()
        #expect(replay.sink.events.map(describeUp) == ["up command 4242"])
        #expect(replay.sink.events.allSatisfy { !$0.down && $0.flags.isEmpty })
        #expect(dir.names.isEmpty)
        #expect(report.released == 1)
        #expect(replay.lines.values == [CrashReplay.releasedLine(1)])
        #expect(replay.lines.values == ["hc-client: released 1 held keys left by an earlier session"])
        #expect(replay.records.values.count == 1)
    }

    // MARK: - Rev 2: releases only, Live only, same pid and launch, visible, kill switch

    @Test func aFileNotMarkedLiveIsRejectedAndNothingPosted() throws {
        let dir = TempDir()
        let contents = HeldInputContents(
            mode: "rehearsal", writer: Self.deadWriter,
            records: [.init(entry: Self.cmd, identity: Self.app)])
        try HeldInputStore(directory: dir.path).write(HeldInputStore.name(writer: Self.deadWriter), contents)
        let replay = Replay(dir)
        let report = replay.run()
        #expect(replay.sink.attempts == 0)
        #expect(report.rejected == 1)
        #expect(dir.names.isEmpty)
        #expect(replay.lines.values == [CrashReplay.rejectedLine])
        #expect(replay.records.values.first?.contains("\"rejected\":true") == true)
    }

    @Test func anEntryThatIsNotAReleaseRejectsTheWholeFile() throws {
        let dir = TempDir()
        try Self.leave([Self.cmd], in: dir)
        let path = dir.file("held-input-31337-42.json")
        let text = try String(contentsOfFile: path, encoding: .utf8).replacingOccurrences(
            of: "\"release\"", with: "\"press\"")
        try Self.overwrite(path, text)
        let replay = Replay(dir)
        #expect(replay.run().rejected == 1)
        #expect(replay.sink.attempts == 0)
    }

    @Test func aNonLiveDownIsUnjournaledAndPostsNothing() {
        let dir = TempDir()
        let journal = HeldInputJournal(
            store: HeldInputStore(directory: dir.path), writer: Self.deadWriter,
            isLive: { false }, identity: { _ in Self.app })
        let sink = FakeEventSink()
        let ledger = HeldLedger(sink: sink, processStart: FakeProcessStarts.alwaysRunning, journal: journal)
        #expect(ledger.down(.modifier(.command), pid: 4242, agent: testAgent) == .unjournaled)
        #expect(sink.attempts == 0)
        #expect(dir.names.isEmpty)
    }

    enum Now: CaseIterable {
        case gone, otherBundle, otherLaunch, unknownLaunchNow, unknownLaunchThen, same
    }

    @Test(arguments: Now.allCases)
    func onlyTheSameAppInstanceGetsTheUp(_ now: Now) throws {
        let dir = TempDir()
        let then = now == .unknownLaunchThen ? AppIdentity(bundle: Self.app.bundle, launchMs: nil) : Self.app
        try Self.leave([Self.cmd], in: dir, identity: then)
        let replay = Replay(dir)
        switch now {
        case .gone: replay.running = [:]
        case .otherBundle:
            replay.running = [4242: AppIdentity(bundle: "com.example.Other", launchMs: Self.app.launchMs)]
        case .otherLaunch:
            replay.running = [4242: AppIdentity(bundle: Self.app.bundle, launchMs: Self.app.launchMs! + 5)]
        case .unknownLaunchNow: replay.running = [4242: AppIdentity(bundle: Self.app.bundle, launchMs: nil)]
        case .unknownLaunchThen, .same: break
        }
        let report = replay.run()
        let released = now == .same
        #expect(replay.sink.events.count == (released ? 1 : 0))
        #expect(report.skipped == (released ? 0 : 1))
        #expect(dir.names.isEmpty)
        if !released { #expect(replay.lines.values.contains(CrashReplay.skippedLine(1))) }
    }

    @Test func aSubMillisecondLaunchDateRoundTripsAsAMatch() throws {
        let date = Date(timeIntervalSince1970: 1_734_000_000.1234567)
        let ms = ProcessFacts.millis(date)
        #expect(ms == 1_734_000_000_123)
        let dir = TempDir()
        try Self.leave([Self.cmd], in: dir, identity: AppIdentity(bundle: "com.example.Sample", launchMs: ms))
        let replay = Replay(dir)
        replay.running = [
            4242: AppIdentity(bundle: "com.example.Sample", launchMs: ProcessFacts.millis(date))
        ]
        #expect(replay.run().released == 1)
        #expect(ProcessFacts.millis(date.addingTimeInterval(0.001)) != ms)
    }

    @Test(arguments: ["true", "TRUE", "0", " 1", "1\n", "", "1 ", "01", "yes"])
    func onlyExactlyOneTurnsTheReplayOff(_ value: String) {
        #expect(CrashReplay.enabled(environment: [CrashReplay.disabledEnvironmentKey: value]))
    }

    @Test func exactlyOneTurnsTheReplayOff() {
        #expect(!CrashReplay.enabled(environment: [CrashReplay.disabledEnvironmentKey: "1"]))
        #expect(CrashReplay.enabled(environment: ["HC_NO_RELEASE_REPLAY_X": "1"]))
    }

    @Test func theKillSwitchLeavesTheFileAndPostsNothing() throws {
        let dir = TempDir()
        try Self.leave([Self.cmd], in: dir)
        let before = try Data(contentsOf: URL(fileURLWithPath: dir.file("held-input-31337-42.json")))
        let replay = Replay(dir)
        replay.run(enabled: false)
        #expect(replay.sink.attempts == 0)
        #expect(try Data(contentsOf: URL(fileURLWithPath: dir.file("held-input-31337-42.json"))) == before)
        #expect(replay.lines.values == [CrashReplay.disabledLine])
        #expect(CrashReplay.enabled(environment: ["HC_NO_RELEASE_REPLAY": "1"]) == false)
        #expect(CrashReplay.enabled(environment: ["HC_NO_RELEASE_REPLAY": "yes"]) == true)
        #expect(CrashReplay.enabled(environment: [:]) == true)
    }

    @Test func nothingToReplayWritesNoLineAndNoRecord() {
        let dir = TempDir()
        let replay = Replay(dir)
        replay.run()
        replay.run(enabled: false)
        #expect(replay.lines.values.isEmpty)
        #expect(replay.records.values.isEmpty)
    }

    // MARK: - Rev 3 item 1: one file per writer

    @Test func anOrphanedOldClientsFileIsLeftAlone() throws {
        let dir = TempDir()
        try Self.leave([Self.cmd], in: dir)
        let replay = Replay(dir)
        replay.alive = [Self.deadWriter.pid: Self.deadWriter.startMs]  // that writer still runs
        let report = replay.run()
        #expect(report.leftAlive == 1)
        #expect(replay.sink.attempts == 0)
        #expect(dir.names == ["held-input-31337-42.json"])
        #expect(replay.lines.values.isEmpty)
    }

    @Test func aFileNamingOurPidWithAnotherStartTimeIsReplayed() throws {
        let dir = TempDir()
        let me = getpid()
        try Self.leave([Self.cmd], in: dir, writer: .init(pid: me, startMs: 1))
        let replay = Replay(dir)
        replay.alive = [me: 999]  // pid reused: we are not the writer
        #expect(replay.run().released == 1)
        #expect(dir.names.isEmpty)
    }

    @Test func anUnreleasedEntrySurvivesALaterLiveSessionInItsOwnFile() throws {
        let dir = TempDir()
        try Self.leave([Self.cmd, Self.shift], in: dir)
        let replay = Replay(dir)
        replay.sink.fail(.init(.modifier(.command), down: false), times: 2)
        let report = replay.run()
        #expect(report.released == 1 && report.failed == 1)
        #expect(replay.lines.values.contains(CrashReplay.failedLine(1)))
        // A new Live session journals its own file; its downs and ups never touch the old one.
        let session = HeldInputJournal(
            store: HeldInputStore(directory: dir.path), writer: .init(pid: 500, startMs: 9), isLive: { true },
            identity: { _ in Self.app })
        let ledger = HeldLedger(
            sink: FakeEventSink(), processStart: FakeProcessStarts.alwaysRunning, journal: session)
        ledger.down(.key(1), pid: 4242, agent: testAgent)
        ledger.up(.key(1), pid: 4242, agent: testAgent)
        ledger.releaseAll()
        guard case .file(let left) = HeldInputStore(directory: dir.path).read("held-input-31337-42.json")
        else {
            Issue.record("the old file should still hold cmd")
            return
        }
        #expect(left.records.map(\.entry) == [Self.cmd])
        #expect(left.writer == Self.deadWriter)
        #expect(left.records.first?.identity == Self.app)
    }

    @Test func aKillSwitchFileSurvivesALiveSession() throws {
        let dir = TempDir()
        try Self.leave([Self.cmd], in: dir)
        let path = dir.file("held-input-31337-42.json")
        let before = try Data(contentsOf: URL(fileURLWithPath: path))
        Replay(dir).run(enabled: false)
        let session = HeldInputJournal(
            store: HeldInputStore(directory: dir.path), writer: .init(pid: 500, startMs: 9), isLive: { true },
            identity: { _ in Self.app })
        let ledger = HeldLedger(
            sink: FakeEventSink(), processStart: FakeProcessStarts.alwaysRunning, journal: session)
        ledger.down(.modifier(.shift), pid: 4242, agent: testAgent)
        ledger.releaseAll()
        #expect(try Data(contentsOf: URL(fileURLWithPath: path)) == before)
        #expect(dir.names == ["held-input-31337-42.json"])
    }

    @Test func malformedNamesAreIgnored() throws {
        let dir = TempDir()
        for name in [
            "held-input-.json", "held-input-12a.json", "held-input-1.json.tmp", "xheld-input-1.json",
        ] {
            FileManager.default.createFile(atPath: dir.file(name), contents: Data("{}".utf8))
        }
        let replay = Replay(dir)
        replay.run()
        #expect(replay.sink.attempts == 0)
        #expect(replay.lines.values.isEmpty)
        #expect(dir.names.count == 4)
    }

    // MARK: - Security review MEDIUM: one bound for the whole replay

    /// `count` files from distinct dead writers, each holding `entries(file)`, every pid running as `app`.
    static func forge(_ count: Int, in dir: TempDir, _ entries: (Int) -> [HeldEntry]) throws -> Replay {
        let replay = Replay(dir)
        for file in 0..<count {
            let held = entries(file)
            try leave(held, in: dir, writer: .init(pid: 40_000 + Int32(file), startMs: 7))
            for entry in held { replay.running[entry.pid] = app }
        }
        return replay
    }

    @Test func manyForgedFilesReleaseAtMostTheLedgerCapacityInTotal() throws {
        let dir = TempDir()
        let replay = try Self.forge(10, in: dir) { file in
            (0..<50).map { HeldEntry(input: .key(UInt16($0)), pid: 1_000 + Int32(file), agent: testAgent) }
        }
        let report = replay.run()
        #expect(replay.sink.events.count <= HeldLedger.capacity)
        #expect(replay.sink.events.count == HeldLedger.capacity)
        #expect(replay.sink.events.allSatisfy { !$0.down })
        #expect(report.leftForLater == 2 && report.rejected == 0)  // files 9 and 10 wait for a later start
        #expect(dir.names.count == 2)  // ...and are left in place
    }

    @Test func theSameKeyInTwoFilesIsReleasedOnce() throws {
        let dir = TempDir()
        let replay = try Self.forge(2, in: dir) { _ in [Self.cmd] }
        let report = replay.run()
        #expect(replay.sink.events.map(describeUp) == ["up command 4242"])
        #expect(report.released == 1 && report.skipped == 1)
        #expect(dir.names.isEmpty)
    }

    @Test func atMostEightFilesAreReadPerStart() throws {
        let dir = TempDir()
        let replay = try Self.forge(9, in: dir) { file in
            [HeldEntry(input: .key(1), pid: 2_000 + Int32(file), agent: testAgent)]
        }
        let report = replay.run()
        #expect(report.released == 8)
        #expect(report.leftForLater == 1 && report.rejected == 0)
        #expect(replay.lines.values.contains(CrashReplay.leftForLaterLine(1)))
        #expect(!replay.lines.values.contains(CrashReplay.rejectedLine))
        #expect(replay.sink.events.count == 8)
        #expect(dir.names.count == 1)
    }

    @Test func liveWritersFilesTakeNoSlotSoARealCrashFileIsStillReplayed() throws {
        let dir = TempDir()
        let replay = Replay(dir)
        for index in 0..<8 {  // "live-looking": their writers run now, and their names sort first
            let writer = HeldInputContents.Writer(pid: 100 + Int32(index), startMs: 5)
            try Self.leave([Self.cmd], in: dir, writer: writer)
            replay.alive[writer.pid] = writer.startMs
        }
        let dead = HeldInputContents.Writer(pid: 900_000, startMs: 5)
        try Self.leave([Self.shift], in: dir, writer: dead)
        let report = replay.run()
        #expect(replay.sink.events.map(describeUp) == ["up shift 4242"])
        #expect(report.leftAlive == 8 && report.leftForLater == 0 && report.rejected == 0)
        #expect(dir.names.count == 8)
        #expect(!dir.exists(HeldInputStore.name(writer: dead)))
    }

    @Test func aFileWhoseNameDoesNotMatchItsWriterIsRejected() throws {
        let dir = TempDir()
        try Self.leave([Self.cmd], in: dir)
        try FileManager.default.moveItem(
            atPath: dir.file("held-input-31337-42.json"), toPath: dir.file("held-input-31337-43.json"))
        let replay = Replay(dir)
        #expect(replay.run().rejected == 1)
        #expect(replay.sink.attempts == 0)
    }

    // MARK: - Security review LOW: a dead writer that had our pid keeps its own file

    @Test func aDeadWriterWithOurPidKeepsItsFileUnderTheKillSwitchAndAfterALiveDown() throws {
        let dir = TempDir()
        let me = getpid()
        let old = HeldInputContents.Writer(pid: me, startMs: 1)
        try Self.leave([Self.cmd], in: dir, writer: old)
        let oldName = HeldInputStore.name(writer: old)
        let before = try Data(contentsOf: URL(fileURLWithPath: dir.file(oldName)))
        let replay = Replay(dir)
        replay.alive = [me: 999]
        replay.run(enabled: false)
        let session = HeldInputJournal(
            store: HeldInputStore(directory: dir.path), writer: .init(pid: me, startMs: 999),
            isLive: { true },
            identity: { _ in Self.app })
        let ledger = HeldLedger(
            sink: FakeEventSink(), processStart: FakeProcessStarts.alwaysRunning, journal: session)
        #expect(ledger.down(.modifier(.shift), pid: 4242, agent: testAgent) == .posted)
        #expect(try Data(contentsOf: URL(fileURLWithPath: dir.file(oldName))) == before)
        #expect(dir.names == [oldName, "held-input-\(me)-999.json"].sorted())
    }

    static func overwrite(_ path: String, _ text: String) throws {
        try Data(text.utf8).write(to: URL(fileURLWithPath: path))
        chmod(path, 0o600)
    }
}
