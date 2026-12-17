import Foundation
import HCInput
import HCInputTestSupport
import Testing

@testable import HCClient

/// F064 (Rev 2 R3 and the two approval LOWs): the startup replay reads each pid's process start **before** its
/// identity and releases only into that process instance. A read error never releases another live client's
/// keys and never drops a record: the file is kept for a later start.
@Suite(.serialized) struct ReplayIdentityTests {
    static let reused: Int64 = FakeProcessStarts.defaultStart + 9_000
    static let name = "held-input-31337-42.json"

    @Test func aPidReusedBetweenTheStartAndIdentityReadsIsSkipped() throws {  // K19
        let dir = TempDir()
        try ReplayTests.leave([ReplayTests.cmd], in: dir)
        let replay = ReplayTests.Replay(dir)
        let starts = replay.starts
        replay.onIdentity = { pid in starts.set(pid, .started(Self.reused)) }
        let report = replay.run()
        #expect(replay.sink.attempts == 0 && report.skipped == 1 && report.released == 0)
        #expect(dir.names.isEmpty)
    }

    @Test func aPidReusedBeforeTheReleaseIsSkipped() throws {
        let dir = TempDir()
        try ReplayTests.leave([ReplayTests.cmd], in: dir)
        let replay = ReplayTests.Replay(dir)
        let starts = replay.starts
        let seen = Box(0)
        starts.hook { pid in
            guard pid == 4242 else { return }
            seen.update { $0 += 1 }
            if seen.get == 2 { starts.set(pid, .started(Self.reused)) }  // the release's own read
        }
        let report = replay.run()
        #expect(replay.sink.attempts == 0 && report.skipped == 1 && report.released == 0)
        #expect(dir.names.isEmpty)
    }

    @Test func theSameProcessIsReleased() throws {
        let dir = TempDir()
        try ReplayTests.leave([ReplayTests.cmd], in: dir)
        let replay = ReplayTests.Replay(dir)
        #expect(replay.run().released == 1 && replay.sink.events.count == 1 && dir.names.isEmpty)
    }

    /// LOW a (by name, before the file is opened): a writer whose start can't be read may still be running.
    @Test func aWriterWithAnUnknownStartIsLeftAlone() throws {
        let dir = TempDir()
        try ReplayTests.leave([ReplayTests.cmd], in: dir)
        let replay = ReplayTests.Replay(dir)
        replay.starts.set(ReplayTests.deadWriter.pid, .unknown)
        let report = replay.run()
        #expect(report.leftAlive == 1 && report.replayed == 0 && replay.sink.attempts == 0)
        #expect(dir.names == [Self.name])
    }

    /// LOW a (the second check, after the file was read): the read turns unknown between the two checks.
    @Test func aWriterWhoseStartTurnsUnknownAfterTheNameCheckIsLeftAlone() throws {
        let dir = TempDir()
        try ReplayTests.leave([ReplayTests.cmd], in: dir)
        let replay = ReplayTests.Replay(dir)
        let starts = replay.starts
        let writer = ReplayTests.deadWriter.pid
        let seen = Box(0)
        starts.set(writer, .noProcess)
        starts.hook { pid in
            guard pid == writer else { return }
            seen.update { $0 += 1 }
            if seen.get == 2 { starts.set(pid, .unknown) }
        }
        let report = replay.run()
        #expect(report.leftAlive == 1 && report.replayed == 0 && replay.sink.attempts == 0)
        #expect(dir.names == [Self.name])
    }

    /// LOW b: a record whose app start can't be read stays in the file for the next start.
    @Test func aRecordWithAnUnknownStartIsKeptForTheNextStart() throws {
        let dir = TempDir()
        try ReplayTests.leave([ReplayTests.cmd, ReplayTests.shift], in: dir)
        let first = ReplayTests.Replay(dir)
        first.starts.set(4242, .unknown)
        let report = first.run()
        #expect(first.sink.attempts == 0 && report.released == 0 && report.failed == 2)
        #expect(dir.names == [Self.name])
        let second = ReplayTests.Replay(dir)
        let again = second.run()
        #expect(again.released == 2 && second.sink.events.count == 2 && dir.names.isEmpty)
    }

    /// K8: after a pid is reused within one session, the journal writes the new app's identity.
    @Test func theJournalIdentityFollowsTheProcessNotThePid() throws {
        let dir = TempDir()
        let store = HeldInputStore(directory: dir.path)
        let apps = Box<[Int64: AppIdentity]>([
            FakeProcessStarts.defaultStart: ReplayTests.app,
            Self.reused: AppIdentity(bundle: "com.example.Other", launchMs: 9),
        ])
        let current = Box(FakeProcessStarts.defaultStart)
        let journal = HeldInputJournal(
            store: store, writer: ReplayTests.deadWriter, isLive: { true },
            identity: { _ in apps.get[current.get] })
        let starts = FakeProcessStarts()
        let ledger = HeldLedger(sink: FakeEventSink(), processStart: starts.source, journal: journal)
        #expect(ledger.down(.modifier(.command), pid: 4242, agent: testAgent) == .posted)
        current.update { $0 = Self.reused }
        starts.set(4242, .started(Self.reused))
        #expect(ledger.down(.key(45), pid: 4242, agent: testAgent) == .posted)
        guard case .file(let contents) = store.read(Self.name) else {
            Issue.record("no file")
            return
        }
        #expect(contents.records.map(\.identity) == [AppIdentity(bundle: "com.example.Other", launchMs: 9)])
    }
}
