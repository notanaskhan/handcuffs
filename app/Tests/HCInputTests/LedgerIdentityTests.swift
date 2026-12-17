import Foundation
import HCInputTestSupport
import Testing

@testable import HCInput

/// F064 H1 (contract § 2, Rev 2 R1/R2): every ledger entry carries its process start; an up goes only to the
/// process instance that got the down. A read error (`.unknown`) still posts the up; a nil start never does.
extension HCInputTests {
    static let reused: Int64 = FakeProcessStarts.defaultStart + 5_000

    func identityLedger(journal: LedgerJournal = NoJournal()) -> (
        FakeEventSink, FakeProcessStarts, HeldLedger
    ) {
        let sink = FakeEventSink()
        let starts = FakeProcessStarts()
        return (sink, starts, HeldLedger(sink: sink, processStart: starts.source, journal: journal))
    }

    @Test func aDownStoresTheProcessStart() {
        let rig = LedgerRig()
        #expect(rig.ledger.down(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.held.map(\.startMs) == [start])
    }

    @Test(arguments: [ProcessStart.noProcess, .unknown])
    func aDownWithoutAKnownStartIsGone(_ read: ProcessStart) {
        let journal = SpyJournal()
        let (sink, starts, ledger) = identityLedger(journal: journal)
        starts.set(pidA, read)
        #expect(ledger.down(.modifier(.command), pid: pidA, agent: agent) == .gone)
        #expect(sink.attempts == 0 && ledger.held.isEmpty && journal.writes.isEmpty)
    }

    @Test func anUpWithTheSameStartPosts() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        #expect(rig.ledger.up(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(rig.sink.events.map(spell) == ["cmd↓{cmd}@4242", "cmd↑{}@4242"])
    }

    @Test(arguments: [ProcessStart.started(reused), .noProcess])
    func anUpToAReusedOrDeadPidIsGone(_ read: ProcessStart) {
        let journal = SpyJournal()
        let (sink, starts, ledger) = identityLedger(journal: journal)
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        starts.set(pidA, read)
        #expect(ledger.up(.modifier(.command), pid: pidA, agent: agent) == .gone)
        #expect(sink.events.filter { !$0.down }.isEmpty && ledger.held.isEmpty)
        #expect(journal.last == [])  // K25: the journal no longer holds it
    }

    @Test func anUpWithAnUnknownStartStillPosts() {  // K18
        let (sink, starts, ledger) = identityLedger()
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        starts.set(pidA, .unknown)
        #expect(ledger.up(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(sink.events.map(spell) == ["cmd↓{cmd}@4242", "cmd↑{}@4242"] && ledger.held.isEmpty)
    }

    @Test func releaseAllSkipsAReusedPidAndReleasesTheRest() {
        let (sink, starts, ledger) = identityLedger()
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        ledger.down(.modifier(.shift), pid: pidB, agent: agent)
        starts.set(pidA, .started(Self.reused))
        let report = ledger.releaseAll()
        #expect(report.skipped.map(\.pid) == [pidA] && report.failed.isEmpty)
        #expect(report.released.map(\.pid) == [pidB])
        #expect(sink.events.filter { !$0.down }.map(spell) == ["shift↑{}@5151"])
        #expect(ledger.held.isEmpty)
    }

    @Test func releaseAllSkipsADeadPidAndPostsOnAnUnknownRead() {
        let (sink, starts, ledger) = identityLedger()
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        ledger.down(.modifier(.shift), pid: pidB, agent: agent)
        starts.set(pidA, .noProcess)
        starts.set(pidB, .unknown)
        let report = ledger.releaseAll()
        #expect(report.skipped.map(\.pid) == [pidA] && report.released.map(\.pid) == [pidB])
        #expect(sink.events.filter { !$0.down }.map(spell) == ["shift↑{}@5151"])
    }

    @Test(arguments: [ProcessStart.unknown, .started(FakeProcessStarts.defaultStart)])
    func aNilStartEntryIsNeverPosted(_ read: ProcessStart) {  // K26
        let (sink, starts, ledger) = identityLedger()
        starts.fallback = read
        ledger.insertForTesting(HeldEntry(input: .modifier(.command), pid: pidA, agent: agent))
        #expect(ledger.up(.modifier(.command), pid: pidA, agent: agent) == .gone)
        ledger.insertForTesting(HeldEntry(input: .modifier(.shift), pid: pidA, agent: agent))
        let report = ledger.releaseAll()
        #expect(report.skipped.count == 1 && report.released.isEmpty)
        #expect(sink.attempts == 0 && ledger.held.isEmpty)
    }

    @Test func aRepeatDownAfterReuseReplacesTheStaleEntryWithoutAnUp() {  // K7
        let (sink, starts, ledger) = identityLedger()
        ledger.down(.key(0), pid: pidA, agent: agent)
        starts.set(pidA, .started(Self.reused))
        #expect(ledger.down(.key(0), pid: pidA, agent: agent) == .posted)
        #expect(sink.events.map(spell) == ["k0↓{}@4242", "k0↓{}@4242"])
        #expect(ledger.held == [HeldEntry(input: .key(0), pid: pidA, agent: agent, startMs: Self.reused)])
    }

    @Test func aStaleCommandDoesNotFlagANewKey() {  // K17, K25
        let journal = SpyJournal()
        let (sink, starts, ledger) = identityLedger(journal: journal)
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        starts.set(pidA, .started(Self.reused))
        #expect(ledger.down(.key(45), pid: pidA, agent: agent) == .posted)
        #expect(sink.events.map(spell) == ["cmd↓{cmd}@4242", "k45↓{}@4242"])
        #expect(ledger.held == [HeldEntry(input: .key(45), pid: pidA, agent: agent, startMs: Self.reused)])
        #expect(journal.writes.map { $0.map(\.input) } == [[.modifier(.command)], [], [.key(45)]])
    }

    @Test func aStaleStuckModifierDoesNotBlock() {  // K6, K17
        let (sink, starts, ledger) = identityLedger()
        sink.fail(.init(.modifier(.command), down: false), times: 2)
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        #expect(ledger.up(.modifier(.command), pid: pidA, agent: agent) == .failed)
        #expect(ledger.up(.modifier(.command), pid: pidA, agent: agent) == .failed)
        #expect(ledger.down(.key(45), pid: pidA, agent: agent) == .stuck)
        starts.set(pidA, .started(Self.reused))
        #expect(ledger.down(.key(45), pid: pidA, agent: agent) == .posted)
        #expect(sink.events.last.map(spell) == "k45↓{}@4242")
    }

    @Test func oneStartReadPerPidPerCall() {  // K20
        let (_, starts, ledger) = identityLedger()
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        #expect(starts.reads == [pidA])
        for input in [HeldInput.modifier(.shift), .key(1)] { ledger.down(input, pid: pidA, agent: agent) }
        for input in [HeldInput.modifier(.option), .key(2)] { ledger.down(input, pid: pidB, agent: agent) }
        let before = starts.reads.count
        ledger.releaseAll()
        #expect(starts.reads.dropFirst(before).sorted() == [pidA, pidB])
    }

    @Test func afterAStopAnUpToAReusedPidIsGone() {
        let stopped = Box(false)
        let (sink, starts) = (FakeEventSink(), FakeProcessStarts())
        let ledger = HeldLedger(sink: sink, processStart: starts.source, isStopped: { stopped.get })
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        stopped.update { $0 = true }
        starts.set(pidA, .started(Self.reused))
        #expect(ledger.up(.modifier(.command), pid: pidA, agent: agent) == .gone)
        #expect(sink.events.count == 1 && ledger.held.isEmpty)
    }

    @Test func restoringStampsTheGivenStartsAndDropsUnstampedPids() {
        let sink = FakeEventSink()
        let starts = FakeProcessStarts()
        let entries = [
            HeldEntry(input: .modifier(.command), pid: pidA, agent: agent),
            HeldEntry(input: .modifier(.shift), pid: pidB, agent: agent),
        ]
        let ledger = HeldLedger.restoring(
            entries, stamps: [pidA: Self.reused], processStart: starts.source, sink: sink)
        #expect(ledger.held == [stamped(entries[0], Self.reused)])
        let report = ledger.releaseAll()  // pidA reads defaultStart now, not the stamp: reused since
        #expect(report.skipped.count == 1 && sink.attempts == 0)
    }

    // MARK: one combo, one process (the executor pins the first down's start)

    @Test func aDownExpectingAnotherStartIsGone() {
        let (sink, starts, ledger) = identityLedger()
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        starts.set(pidA, .started(Self.reused))
        #expect(ledger.down(.modifier(.shift), pid: pidA, agent: agent, expecting: start) == .gone)
        #expect(sink.events.count == 1 && ledger.held.isEmpty)  // the stale cmd was dropped, not released
    }

    @Test func anUnheldUpExpectingAnotherStartIsNotPosted() {
        let (sink, starts, ledger) = identityLedger()
        starts.set(pidA, .started(Self.reused))
        #expect(ledger.up(.key(0), pid: pidA, agent: agent, expecting: start) == .gone)
        starts.set(pidA, .noProcess)
        #expect(ledger.up(.key(0), pid: pidA, agent: agent, expecting: start) == .gone)
        #expect(sink.attempts == 0)
        starts.set(pidA, .unknown)
        #expect(ledger.up(.key(0), pid: pidA, agent: agent, expecting: start) == .posted)
        starts.set(pidA, .started(start))
        #expect(ledger.up(.key(0), pid: pidA, agent: agent, expecting: start) == .posted)
    }

    // MARK: security review a: the stamp comes from the down itself

    @Test func aDownReportsTheStartItRecorded() {
        let (sink, starts, ledger) = identityLedger()
        var stamp: Int64?
        #expect(ledger.down(.modifier(.command), pid: pidA, agent: agent, started: &stamp) == .posted)
        #expect(stamp == start)
        sink.fail(.init(.modifier(.shift), down: true))
        #expect(ledger.down(.modifier(.shift), pid: pidA, agent: agent, started: &stamp) == .failed)
        #expect(stamp == start)  // the failed down is held, so its up is owed under this start
        starts.set(pidB, .started(Self.reused))
        #expect(ledger.down(.key(1), pid: pidB, agent: agent, started: &stamp) == .posted)
        #expect(stamp == Self.reused)
    }

    @Test func aDownThatHoldsNothingReportsNoStart() {
        let (sink, starts, ledger) = identityLedger()
        var stamp: Int64? = 42
        starts.set(pidA, .unknown)
        #expect(ledger.down(.key(1), pid: pidA, agent: agent, started: &stamp) == .gone)
        #expect(stamp == nil)
        stamp = 42
        #expect(
            ledger.down(.key(1), pid: pidB, agent: agent, expecting: Self.reused, started: &stamp) == .gone)
        #expect(stamp == nil)
        stamp = 42
        #expect(ledger.down(.key(56), pid: pidB, agent: agent, started: &stamp) == .invalid)
        #expect(stamp == nil)
        sink.fail(.init(.modifier(.command), down: false), times: 2)
        ledger.down(.modifier(.command), pid: pidB, agent: agent)
        ledger.up(.modifier(.command), pid: pidB, agent: agent)
        stamp = 42
        #expect(ledger.down(.key(2), pid: pidB, agent: agent, started: &stamp) == .stuck)
        #expect(stamp == nil)
        _ = ledger.releaseAll()
        stamp = 42
        #expect(ledger.down(.key(3), pid: pidB, agent: agent, started: &stamp) == .sealed)
        #expect(stamp == nil)
    }

    /// K25b: a release that only skips still rewrites the journal, once, to empty.
    @Test func aReleaseThatOnlySkipsRewritesTheJournal() {
        let journal = SpyJournal()
        let (sink, starts, ledger) = identityLedger(journal: journal)
        ledger.down(.modifier(.command), pid: pidA, agent: agent)
        #expect(journal.writes.count == 1)
        starts.set(pidA, .noProcess)
        let report = ledger.releaseAll()
        #expect(report.skipped.count == 1 && report.released.isEmpty && report.failed.isEmpty)
        #expect(journal.writes.count == 2 && journal.last == [])
        #expect(sink.events.count == 1 && ledger.held.isEmpty)
    }
}
