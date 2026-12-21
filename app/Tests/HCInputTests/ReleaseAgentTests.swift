import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// F185 (ADR 0051, contract § 3.1, T-L1): `release(agent:)` frees one agent's held input after a task cancel,
/// under `releaseAll`'s rules, without sealing the ledger.
extension HCInputTests {
    @Test func releaseAgentDoesNotSeal() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.ledger.down(.key(12), pid: pidA, agent: agent)
        let report = rig.ledger.release(agent: agent)
        #expect(report.released.map(\.input) == [.key(12), .modifier(.command)])  // last in, first out
        #expect(report.failed.isEmpty)
        #expect(rig.ledger.held.isEmpty)
        // Not sealed: the next task's downs still post.
        #expect(rig.ledger.down(.key(0), pid: pidA, agent: agent) == .posted)
        // `releaseAll` still seals.
        rig.ledger.releaseAll()
        #expect(rig.ledger.down(.key(1), pid: pidA, agent: agent) == .sealed)
    }

    @Test func releaseAgentLeavesOtherAgentsHeld() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.shift), pid: pidA, agent: "agt_other")
        rig.ledger.down(.key(3), pid: pidA, agent: agent)
        let report = rig.ledger.release(agent: agent)
        #expect(report.released.map(\.input) == [.key(3)])
        #expect(rig.ledger.held.map(\.agent) == ["agt_other"])
        // The other agent's shift is still down.
        #expect(rig.sink.events.map(spell).last == "k3↑{shift}@4242")
    }

    @Test func releaseAgentRetriesOnceThenReportsTheFailure() {
        let rig = LedgerRig()
        rig.ledger.down(.key(5), pid: pidA, agent: agent)
        rig.sink.fail(FakeEventSink.Match(.key(5), down: false), times: 1)
        #expect(rig.ledger.release(agent: agent).failed.isEmpty)  // the retry posted it
        rig.ledger.down(.key(6), pid: pidA, agent: agent)
        rig.sink.fail(FakeEventSink.Match(.key(6), down: false), times: 2)
        let report = rig.ledger.release(agent: agent)
        #expect(report.failed.map(\.input) == [.key(6)])
        #expect(rig.ledger.held.map(\.input) == [.key(6)])  // still held: a later release can retry it
    }

    @Test func releaseAgentDropsAGoneProcessWithoutAnUp() {
        let rig = LedgerRig()
        rig.ledger.down(.key(7), pid: pidA, agent: agent)
        rig.starts.set(pidA, .noProcess)
        let posts = rig.sink.events.count
        let report = rig.ledger.release(agent: agent)
        #expect(report.skipped.map(\.input) == [.key(7)])
        #expect(rig.sink.events.count == posts)
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func releaseAgentRewritesTheJournal() {
        let journal = RecordingJournal()
        let starts = FakeProcessStarts()
        let ledger = HeldLedger(sink: FakeEventSink(), processStart: starts.source, journal: journal)
        ledger.down(.key(8), pid: pidA, agent: agent)
        ledger.down(.key(9), pid: pidA, agent: "agt_other")
        ledger.release(agent: agent)
        #expect(journal.last?.map(\.agent) == ["agt_other"])
    }
}

/// The last entries written to the journal.
final class RecordingJournal: LedgerJournal, @unchecked Sendable {
    private let lock = NSLock()
    private var writes: [[HeldEntry]] = []

    func write(_ entries: [HeldEntry]) throws { lock.withLock { writes.append(entries) } }

    var last: [HeldEntry]? { lock.withLock { writes.last } }
}
