import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCReach
import Testing

@testable import HCClient

/// F065 security review fixes: a kept failure re-acquired (MEDIUM), the record rewritten after every `false`
/// and the release budget counting the lock wait (LOW).
extension HCClientTests {
    /// A replay of `rig`'s record as if the client had crashed: every `LeaseRig` pid still runs the same launch.
    func crashReplay(_ rig: LeaseRig) -> FakeAXFlagBackend {
        let flags = FakeAXFlagBackend()
        let apps = (Int32(501)...506).map { pid in
            RunningApp(
                pid: pid, bundleID: LeaseRig.key(pid).bundleID, name: "A",
                launchDate: Date(timeIntervalSince1970: 1_700_000_000),
                bundlePath: "/Applications/App\(pid).app")
        }
        let running = Unchecked(value: apps)
        let context = AXFlagReplay.Context(
            store: rig.journal.store, processStart: { _ in .noProcess },
            appFacts: { pid in running.value.first { $0.pid == pid } },
            fs: FakeBundleFS(electron: Set(apps.compactMap(\.bundlePath))), backend: flags,
            own: OwnApps(pids: [], bundleIDs: []), log: { _ in }, record: { _ in })
        AXFlagReplay.run(context, enabled: true, privateMode: false)
        return flags
    }

    @Test func aKeptFailureIsRetriedBeforeTheSameLaunchIsAcquiredAgain() throws {
        let rig = LeaseRig()
        let key = LeaseRig.key(501)
        rig.flags.script(pid: 501, on: false, [.failed(-25_200)])
        #expect(rig.lease.acquire(key, agent: "agt_a") == .held)
        rig.lease.release(key)
        #expect(rig.lease.keptKeys == [key])
        #expect(rig.lease.acquire(key, agent: "agt_a") == .held)
        #expect(
            rig.flags.writes == [
                .init(pid: 501, on: true), .init(pid: 501, on: false), .init(pid: 501, on: false),
                .init(pid: 501, on: true),
            ])
        #expect(rig.lease.keptKeys.isEmpty)
        #expect(rig.recorded == [key])  // decodes, one entry
        // Crash now: the next start sends exactly the one balancing `false`.
        let replay = crashReplay(rig)
        #expect(replay.writes == [.init(pid: 501, on: false)])
    }

    @Test func aKeptFailureThatFailsAgainBlocksTheNewTrue() {
        let rig = LeaseRig()
        let key = LeaseRig.key(501)
        rig.flags.script(pid: 501, on: false, [.failed(-25_200), .failed(-25_200)])
        #expect(rig.lease.acquire(key, agent: "agt_a") == .held)
        rig.lease.release(key)
        #expect(rig.lease.acquire(key, agent: "agt_a") == .keptFailing)
        #expect(rig.flags.trues() == 1)
        #expect(rig.recorded == [key])
        #expect(crashReplay(rig).writes == [.init(pid: 501, on: false)])
    }

    @Test func theProbeSkipsALaunchWhoseFalseKeepsFailing() throws {
        let flags = FakeAXFlagBackend()
        flags.script(pid: editorPID, on: false, [.failed(-25_200), .failed(-25_200)])
        let rig = ProbeRig(.hidden, flags: flags)
        _ = try rig.capability(at: 0)
        rig.lease.release(editorKey)
        _ = try rig.capability(at: 1)
        #expect(rig.probe.skipped == [.keptFailing])
        #expect(flags.trues() == 1)
    }

    @Test func theRecordIsRewrittenAfterEachFalse() {
        let rig = LeaseRig()
        for pid: Int32 in 501...503 { #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_a") == .held) }
        let seen = SeenRecords()
        let journal = rig.journal
        rig.flags.onSet = { write in
            guard !write.on,
                case .data(let data) = journal.store.rawRead(
                    journal.name, maxBytes: AXFlagJournal.maxBytes, isName: AXFlagJournal.isName)
            else { return }
            seen.add(AXFlagJournal.decode(data)?.keys.map(\.pid) ?? [])
        }
        rig.lease.releaseAll(.signal)
        // While the `false` for 502 is in flight, 501 is already gone from the record; and so on.
        #expect(seen.values == [[501, 502, 503], [502, 503], [503]])
        #expect(rig.recorded.isEmpty)
    }

    @Test func idleAndSwitchReleasesRewriteTheRecordPerFalse() {
        let rig = LeaseRig()
        rig.clock.set(0)
        for pid: Int32 in [501, 502] {
            #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_\(pid)") == .held)
        }
        let seen = SeenRecords()
        let journal = rig.journal
        rig.flags.onSet = { write in
            guard !write.on,
                case .data(let data) = journal.store.rawRead(
                    journal.name, maxBytes: AXFlagJournal.maxBytes, isName: AXFlagJournal.isName)
            else { return seen.add([]) }
            seen.add(AXFlagJournal.decode(data)?.keys.map(\.pid) ?? [])
        }
        rig.clock.set(30)
        rig.lease.tick()
        #expect(seen.values == [[501, 502], [502]])
    }

    @Test func theReleaseBudgetCountsTheLockWait() throws {
        let rig = LeaseRig()
        for pid: Int32 in [501, 502] {
            #expect(rig.lease.acquire(LeaseRig.key(pid), agent: "agt_a") == .held)
        }
        let inside = DispatchSemaphore(value: 0)
        let clock = rig.clock
        rig.flags.onSet = { write in
            guard write.on else { return }
            inside.signal()
            Thread.sleep(forTimeInterval: 0.2)  // holds the lease lock while the release waits
            clock.advance(0.4)
        }
        let lease = rig.lease
        let acquirer = Thread { _ = lease.acquire(LeaseRig.key(503), agent: "agt_a") }
        acquirer.start()
        inside.wait()
        rig.lease.releaseAll(.signal)  // starts at 0, gets the lock at 0.4: no whole call fits any more
        #expect(rig.flags.falses() == 0)
        #expect(rig.recorded.map(\.pid) == [501, 502, 503])
    }
}

final class SeenRecords: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [[Int32]] = []
    func add(_ pids: [Int32]) { lock.withLock { items.append(pids) } }
    var values: [[Int32]] { lock.withLock { items } }
}
