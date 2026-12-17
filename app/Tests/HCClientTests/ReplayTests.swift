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

        init(_ dir: TempDir) {
            self.dir = dir
        }

        var store: HeldInputStore { HeldInputStore(directory: dir.path) }

        @discardableResult
        func run(enabled: Bool = true) -> ReplayReport {
            let (alive, running, lines, records) = (alive, running, lines, records)
            return CrashReplay.run(
                CrashReplay.Context(
                    store: store, processStart: { alive[$0] }, identity: { running[$0] }, sink: sink,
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
            store: HeldInputStore(directory: dir.path), name: HeldInputStore.name(pid: writer.pid),
            writer: writer,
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
                name: HeldInputStore.name(pid: Self.deadWriter.pid),
                writer: Self.deadWriter, isLive: { true }, identity: { _ in Self.app })
            let ledger = HeldLedger(sink: FakeEventSink(), journal: journal)
            #expect(ledger.down(.modifier(.command), pid: 4242, agent: testAgent) == .posted)
        }
        #expect(dir.names == ["held-input-31337.json"])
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
        try HeldInputStore(directory: dir.path).write(HeldInputStore.name(pid: 31337), contents)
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
        let path = dir.file("held-input-31337.json")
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
            store: HeldInputStore(directory: dir.path), name: "held-input-1.json", writer: Self.deadWriter,
            isLive: { false }, identity: { _ in Self.app })
        let sink = FakeEventSink()
        let ledger = HeldLedger(sink: sink, journal: journal)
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

    @Test func theKillSwitchLeavesTheFileAndPostsNothing() throws {
        let dir = TempDir()
        try Self.leave([Self.cmd], in: dir)
        let before = try Data(contentsOf: URL(fileURLWithPath: dir.file("held-input-31337.json")))
        let replay = Replay(dir)
        replay.run(enabled: false)
        #expect(replay.sink.attempts == 0)
        #expect(try Data(contentsOf: URL(fileURLWithPath: dir.file("held-input-31337.json"))) == before)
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
        #expect(dir.names == ["held-input-31337.json"])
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
            store: HeldInputStore(directory: dir.path), name: "held-input-500.json",
            writer: .init(pid: 500, startMs: 9), isLive: { true }, identity: { _ in Self.app })
        let ledger = HeldLedger(sink: FakeEventSink(), journal: session)
        ledger.down(.key(1), pid: 4242, agent: testAgent)
        ledger.up(.key(1), pid: 4242, agent: testAgent)
        ledger.releaseAll()
        guard case .file(let left) = HeldInputStore(directory: dir.path).read("held-input-31337.json") else {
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
        let path = dir.file("held-input-31337.json")
        let before = try Data(contentsOf: URL(fileURLWithPath: path))
        Replay(dir).run(enabled: false)
        let session = HeldInputJournal(
            store: HeldInputStore(directory: dir.path), name: "held-input-500.json",
            writer: .init(pid: 500, startMs: 9), isLive: { true }, identity: { _ in Self.app })
        let ledger = HeldLedger(sink: FakeEventSink(), journal: session)
        ledger.down(.modifier(.shift), pid: 4242, agent: testAgent)
        ledger.releaseAll()
        #expect(try Data(contentsOf: URL(fileURLWithPath: path)) == before)
        #expect(dir.names == ["held-input-31337.json"])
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

    static func overwrite(_ path: String, _ text: String) throws {
        try Data(text.utf8).write(to: URL(fileURLWithPath: path))
        chmod(path, 0o600)
    }
}
