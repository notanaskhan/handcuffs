import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// F033: the ledger's write-ahead journal and the sealed `restoring` ledger (contract "HCInput: ledger
/// persistence seam").
extension HCInputTests {
    /// Records every snapshot (and the sink's posts) in one order; can be told to fail.
    final class SpyJournal: LedgerJournal, @unchecked Sendable {
        private let lock = NSLock()
        private var snapshots: [[HeldEntry]] = []
        private var failing = false
        let order: Order?

        init(order: Order? = nil) {
            self.order = order
        }

        var writes: [[HeldEntry]] { lock.withLock { snapshots } }
        var last: [HeldEntry]? { writes.last }

        func fail(_ value: Bool) { lock.withLock { failing = value } }

        func write(_ entries: [HeldEntry]) throws {
            try lock.withLock {
                if failing { throw CocoaError(.fileWriteUnknown) }
                snapshots.append(entries)
            }
            order?.add("journal \(entries.count)")
        }
    }

    final class Order: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [String] = []
        func add(_ item: String) { lock.withLock { items.append(item) } }
        var values: [String] { lock.withLock { items } }
    }

    static func journaled(_ journal: SpyJournal, order: Order? = nil) -> (FakeEventSink, HeldLedger) {
        let sink = FakeEventSink(onPost: { event in order?.add(spell(event)) })
        return (sink, HeldLedger(sink: sink, processStart: FakeProcessStarts.alwaysRunning, journal: journal))
    }

    @Test func aDownIsJournaledBeforeItIsPosted() {
        let order = Order()
        let journal = SpyJournal(order: order)
        let (_, ledger) = Self.journaled(journal, order: order)
        #expect(ledger.down(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(order.values == ["journal 1", "cmd↓{cmd}@4242"])
        #expect(journal.last?.map(\.input) == [.modifier(.command)])
    }

    @Test func aFailedJournalWriteRefusesTheDownAndPostsNothing() {
        let journal = SpyJournal()
        journal.fail(true)
        let (sink, ledger) = Self.journaled(journal)
        #expect(ledger.down(.modifier(.command), pid: pidA, agent: agent) == .unjournaled)
        #expect(sink.attempts == 0)
        #expect(ledger.held.isEmpty)
        journal.fail(false)
        #expect(ledger.down(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(sink.events.count == 1)
    }

    @Test func aRepeatDownDoesNotRewrite() {
        let journal = SpyJournal()
        let (_, ledger) = Self.journaled(journal)
        ledger.down(.key(0), pid: pidA, agent: agent)
        ledger.down(.key(0), pid: pidA, agent: agent)
        #expect(journal.writes.count == 1)
    }

    @Test func movingAHeldButtonRewritesTheJournalOrRefusesTheDown() {
        let journal = SpyJournal()
        let (sink, ledger) = Self.journaled(journal)
        let first = InputPoint(x: 1, y: 2)
        let moved = InputPoint(x: 30, y: 40)
        #expect(ledger.down(.button(.left), pid: pidA, agent: agent, at: first) == .posted)
        #expect(ledger.down(.button(.left), pid: pidA, agent: agent, at: first) == .posted)
        #expect(journal.writes.count == 1)  // same point: no rewrite
        #expect(ledger.down(.button(.left), pid: pidA, agent: agent, at: moved) == .posted)
        #expect(journal.writes.count == 2)
        #expect(journal.last?.first?.location == moved)
        journal.fail(true)
        let posts = sink.attempts
        #expect(ledger.down(.button(.left), pid: pidA, agent: agent, at: first) == .unjournaled)
        #expect(sink.attempts == posts)  // nothing posted
        #expect(ledger.held.first?.location == moved)  // the point the journal has is kept
    }

    @Test func anUpAndAReleaseRewriteWhatIsStillHeld() {
        let journal = SpyJournal()
        let (_, ledger) = Self.journaled(journal)
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        ledger.down(.key(1), pid: pidA, agent: agent)
        ledger.up(.key(1), pid: pidA, agent: agent)
        #expect(journal.last?.map(\.input) == [.modifier(.command)])
        let report = ledger.releaseAll()
        #expect(journal.last == [])
        #expect(!report.journalFailed)
        let writes = journal.writes.count
        ledger.releaseAll()  // nothing released: no I/O
        #expect(journal.writes.count == writes)
    }

    @Test func aFailedRewriteAfterReleaseIsReportedNotFatal() {
        let journal = SpyJournal()
        let (sink, ledger) = Self.journaled(journal)
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        journal.fail(true)
        let report = ledger.releaseAll()
        #expect(report.journalFailed)
        #expect(report.released.count == 1)
        #expect(sink.events.map(spell) == ["cmd↓{cmd}@4242", "cmd↑{}@4242"])
    }

    @Test func aRestoredLedgerOnlyReleases() {
        let sink = FakeEventSink()
        let journal = SpyJournal()
        let entries = [
            HeldEntry(input: .modifier(.command), pid: pidA, agent: agent),
            HeldEntry(input: .key(0), pid: pidA, agent: agent),
            HeldEntry(input: .button(.left), pid: pidB, agent: agent, location: InputPoint(x: 3, y: 4)),
        ]
        let ledger = HeldLedger.restoring(
            entries, stamps: [pidA: start, pidB: start], processStart: FakeProcessStarts.alwaysRunning,
            sink: sink, journal: journal)
        #expect(ledger.held == entries.map { stamped($0) })
        #expect(sink.attempts == 0)  // restoring posts nothing
        #expect(journal.writes.isEmpty)
        #expect(ledger.down(.key(5), pid: pidA, agent: agent) == .sealed)
        let report = ledger.releaseAll()
        #expect(report.released.count == 3)
        #expect(sink.events.allSatisfy { !$0.down })
        #expect(sink.events.map(spell) == ["left↑{}@5151 at 3,4", "k0↑{cmd}@4242", "cmd↑{}@4242"])
        #expect(journal.last == [])
    }

    @Test func restoringDropsInvalidRepeatedAndOverflowingEntries() {
        var entries = [
            HeldEntry(input: .key(56), pid: pidA, agent: agent),  // a modifier keycode as a key
            HeldEntry(input: .button(.left), pid: pidA, agent: agent),  // a button without a point
            HeldEntry(input: .key(1), pid: pidA, agent: agent),
            HeldEntry(input: .key(1), pid: pidA, agent: agent),  // repeated
        ]
        entries += (0..<80).map {
            HeldEntry(input: .key(UInt16($0 % 50)), pid: 100 + Int32($0), agent: agent)
        }
        let stamps = Dictionary(uniqueKeysWithValues: (Set(entries.map(\.pid))).map { ($0, start) })
        let ledger = HeldLedger.restoring(
            entries, stamps: stamps, processStart: FakeProcessStarts.alwaysRunning, sink: FakeEventSink())
        #expect(ledger.held.count == HeldLedger.capacity)
        #expect(ledger.held.first == HeldEntry(input: .key(1), pid: pidA, agent: agent, startMs: start))
    }
}
