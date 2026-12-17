import Foundation
import HCAccess
import HCAccessTestSupport
import HCStop
import Testing

@testable import HCClient

/// F065 test step 4 ("flag unset on release of claim") at the lease level, plus the kill-time budget
/// (Rev 2 item 2). Every case ends balanced.
struct LeaseRig {
    let flags = FakeAXFlagBackend()
    let clock = ManualNow()
    let dir = TempDir()
    let live: LiveApps
    let lease: AXFlagLease
    let journal: AXFlagJournal

    init(pids: [Int32] = [501, 502, 503, 504, 505, 506], stopped: StopLatch = StopLatch()) {
        live = LiveApps(pids: pids)
        journal = AXFlagJournal(
            store: HeldInputStore(directory: dir.path),
            writer: HeldInputContents.Writer(pid: 777, startMs: 1_000))
        let live = live
        lease = AXFlagLease(
            backend: flags, records: journal, identity: { live.identity($0) }, now: clock.now,
            isStopped: { stopped.isStopped })
    }

    static func key(_ pid: Int32) -> LaunchKey {
        LaunchKey(pid: pid, bundleID: "com.example.App\(pid)", launchMs: 1_700_000_000_000)
    }

    var recorded: [LaunchKey] {
        guard
            case .data(let data) = journal.store.rawRead(
                journal.name, maxBytes: AXFlagJournal.maxBytes, isName: AXFlagJournal.isName),
            let decoded = AXFlagJournal.decode(data)
        else { return [] }
        return decoded.keys
    }
}

/// Which pids still run (as `LeaseRig.key` launches).
final class LiveApps: @unchecked Sendable {
    private let lock = NSLock()
    private var pids: Set<Int32>

    init(pids: [Int32]) { self.pids = Set(pids) }

    func kill(_ pid: Int32) { _ = lock.withLock { pids.remove(pid) } }

    func identity(_ pid: Int32) -> AppIdentity? {
        guard lock.withLock({ pids.contains(pid) }) else { return nil }
        let key = LeaseRig.key(pid)
        return AppIdentity(bundle: key.bundleID, launchMs: key.launchMs)
    }
}

extension HCClientTests {
    @Test func switchingToAnotherAppReleasesTheOldOne() {
        let rig = LeaseRig()
        #expect(rig.lease.acquire(LeaseRig.key(501), agent: "agt_a") == .held)
        rig.lease.observed(agent: "agt_a", key: LeaseRig.key(502))
        #expect(rig.flags.writes == [.init(pid: 501, on: true), .init(pid: 501, on: false)])
        #expect(rig.recorded.isEmpty)
        #expect(rig.flags.balanced)
    }

    @Test func aSecondAgentKeepsTheLeaseUntilItLeavesToo() {
        let rig = LeaseRig()
        #expect(rig.lease.acquire(LeaseRig.key(501), agent: "agt_a") == .held)
        #expect(rig.lease.acquire(LeaseRig.key(501), agent: "agt_b") == .held)
        #expect(rig.flags.trues() == 1)
        rig.lease.observed(agent: "agt_a", bundleID: "com.example.Other")
        #expect(rig.flags.falses() == 0)
        rig.lease.observed(agent: "agt_b", key: LeaseRig.key(502))
        #expect(rig.flags.falses(501) == 1)
        #expect(rig.flags.balanced)
    }

    @Test func idleFor30SecondsReleases() {
        let rig = LeaseRig()
        rig.clock.set(10)
        #expect(rig.lease.acquire(LeaseRig.key(501), agent: "agt_a") == .held)
        rig.clock.set(39.9)
        rig.lease.tick()
        #expect(rig.flags.falses() == 0)
        rig.clock.set(20)
        rig.lease.observed(agent: "agt_a", key: LeaseRig.key(501))
        rig.clock.set(49.9)
        rig.lease.tick()
        #expect(rig.flags.falses() == 0)
        rig.clock.set(50)
        rig.lease.tick()
        #expect(rig.flags.falses(501) == 1)
        #expect(rig.recorded.isEmpty)
        #expect(rig.flags.balanced)
    }

    @Test func releaseAllSendsOneFalsePerAppAndIsIdempotent() {
        let rig = LeaseRig()
        for pid: Int32 in [501, 502] {
            #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_a") == .held)
        }
        rig.lease.releaseAll(.manual)
        rig.lease.releaseAll(.exit)
        #expect(rig.flags.falses(501) == 1 && rig.flags.falses(502) == 1)
        #expect(rig.recorded.isEmpty)
        #expect(!FileManager.default.fileExists(atPath: rig.dir.file(rig.journal.name)))
        #expect(rig.flags.balanced)
    }

    @Test func anAppThatIsGoneGetsNoCall() {
        let rig = LeaseRig()
        #expect(rig.lease.acquire(LeaseRig.key(501), agent: "agt_a") == .held)
        rig.live.kill(501)
        rig.lease.releaseAll(.manual)
        #expect(rig.flags.writes == [.init(pid: 501, on: true)])
        #expect(rig.recorded.isEmpty)
    }

    @Test func aTimedOutFalseCountsAsSentAndADefiniteFailureIsKept() {
        let rig = LeaseRig()
        rig.flags.script(pid: 501, on: false, [.maybeApplied])
        rig.flags.script(pid: 502, on: false, [.failed(-25_200)])
        for pid: Int32 in [501, 502] {
            #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_a") == .held)
        }
        rig.lease.release(LeaseRig.key(501))
        rig.lease.release(LeaseRig.key(502))
        #expect(rig.lease.heldKeys.isEmpty)
        #expect(rig.lease.keptKeys == [LeaseRig.key(502)])
        #expect(rig.recorded == [LeaseRig.key(502)])
        rig.lease.releaseAll(.exit)  // the kept failure is retried once more
        #expect(rig.flags.falses(502) == 2)
        #expect(rig.recorded.isEmpty)
    }

    @Test func theCapIsFourRecordEntries() {
        let rig = LeaseRig()
        for pid: Int32 in 501...504 { #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_a") == .held) }
        #expect(rig.lease.acquire(LeaseRig.key(505), agent: "agt_a") == .capFull)
        #expect(rig.flags.trues() == 4)
        rig.lease.releaseAll(.exit)
        #expect(rig.flags.balanced)
    }

    @Test func releaseAllStopsAtTheBudgetAndTheRecordKeepsTheRest() {
        let rig = LeaseRig()
        for pid: Int32 in 501...504 { #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_a") == .held) }
        for pid: Int32 in [501, 502] { rig.flags.script(pid: pid, on: false, [.failed(-25_200)]) }
        rig.lease.release(LeaseRig.key(501))
        rig.lease.release(LeaseRig.key(502))
        #expect(rig.lease.keptKeys.count == 2)
        // 2 held + 2 kept = the cap's 4 entries; each `false` now takes 0.12 s of the 0.5 s budget.
        let clock = rig.clock
        rig.flags.onSet = { write in if !write.on { clock.advance(0.12) } }
        let before = rig.flags.falses()
        rig.lease.releaseAll(.signal)
        let sent = rig.flags.falses() - before
        #expect(sent == 3)  // at 0, 0.12 and 0.24 s; a 4th would start at 0.36 s with < 0.15 s left
        #expect(rig.recorded.count == 1)
    }

    @Test func releaseAllWithFastCallsReleasesEverything() {
        let rig = LeaseRig()
        for pid: Int32 in 501...504 { #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_a") == .held) }
        rig.lease.releaseAll(.signal)
        #expect(rig.flags.falses() == 4)
        #expect(rig.recorded.isEmpty)
        #expect(rig.flags.balanced)
    }
}
