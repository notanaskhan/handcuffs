import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import HCReach
import HCStop
import Testing

@testable import HCClient

/// F065 contract "Safety" and Rev 2 items 7, 10 and the off switch: every case asserts the exact writes.
extension HCClientTests {
    @Test func aNonElectronAppKeepsTheNativeClassificationAndIsNeverWritten() throws {
        let rig = ProbeRig(.hidden, fs: FakeBundleFS(electron: []))
        let native = ProbeRig(.hidden, fs: FakeBundleFS(electron: []))
        #expect(try rig.capability(at: 0) == .axRich)  // ObserveService.capability: rows, no errors
        _ = try rig.capability(at: 3)
        #expect(rig.flags.writes.isEmpty)
        #expect(rig.flags.trusts == 0)
        #expect(rig.journalBytes == nil)
        #expect(rig.fs.calls == [editorPath + ElectronDetect.marker])  // one call per launch, cached
        #expect(try native.capability(at: 0) == rig.capability(at: 5))
    }

    @Test func privateModeNeverWritesNotEvenToThePrivateApp() throws {
        let rig = ProbeRig(
            .hidden, grows: .grown, privateMode: PrivateLatch(environment: ["HC_PRIVATE_APP": editorID]))
        var request = try observeBody(bundle: editorID)
        request.privateApp = editorID
        rig.clock.set(0)
        let result = rig.service.queue.sync { rig.service.observe(request, agent: "agt_cli") }
        guard case .observed(let observation) = result else {
            Issue.record("private app not observed")
            return
        }
        #expect(observation.capability == .opaque)  // the hidden tree's own shape
        #expect(rig.flags.writes.isEmpty)
        #expect(rig.probe.skipped == [.privateMode])
    }

    @Test func ourOwnProcessIsNeverWritten() throws {
        let byPID = ProbeRig(.hidden, own: OwnApps(pids: [editorPID], bundleIDs: []))
        let byBundle = ProbeRig(.hidden, own: OwnApps(pids: [], bundleIDs: [editorID]))
        _ = try byPID.capability(at: 0)
        _ = try byBundle.capability(at: 0)
        #expect(byPID.flags.writes.isEmpty && byBundle.flags.writes.isEmpty)
        #expect(byPID.fs.calls.isEmpty && byBundle.fs.calls.isEmpty)  // never even detected
    }

    @Test func untrustedMeansNoWriteAndNoRecord() throws {
        let rig = ProbeRig(.hidden, flags: FakeAXFlagBackend(trusted: false))
        #expect(try rig.capability(at: 0) == .opaque)
        #expect(rig.flags.writes.isEmpty)
        #expect(rig.journalBytes == nil)
        #expect(rig.probe.skipped == [.untrusted])
    }

    @Test(arguments: [AXFlagResult.untrusted, .unsupported(-25_208), .failed(-25_200)])
    func aRefusedSetIsFinalForTheLaunch(_ refusal: AXFlagResult) throws {
        let flags = FakeAXFlagBackend()
        flags.script(pid: editorPID, on: true, [refusal])
        let rig = ProbeRig(.hidden, flags: flags)
        #expect(try rig.capability(at: 0) == .opaque)
        #expect(rig.journalBytes == nil)
        #expect(rig.probe.state(editorKey) == .refused)
        _ = try rig.capability(at: 10)
        #expect(rig.flags.writes == [.init(pid: editorPID, on: true)])
        #expect(rig.lease.entryCount == 0)
    }

    @Test func aRecordThatCannotBeWrittenMeansNoWrite() throws {
        let dir = TempDir()
        chmod(dir.path, 0o755)
        let rig = ProbeRig(.hidden, runDir: dir.path)
        #expect(try rig.capability(at: 0) == .opaque)
        #expect(rig.flags.writes.isEmpty)
        #expect(rig.probe.skipped == [.recordFailed])
    }

    @Test func theCapCountsRecordEntriesIncludingKeptFailures() throws {
        let others = (Int32(1)...4).map {
            RunningApp(pid: $0, bundleID: "com.example.App\($0)", name: "A", launchDate: editorLaunch)
        }
        let editor = RunningApp(
            pid: editorPID, bundleID: editorID, name: "Editor", launchDate: editorLaunch,
            bundlePath: editorPath)
        let live = ProbeRig(.hidden, apps: [editor] + others)
        for pid in Int32(1)...4 {
            live.flags.script(pid: pid, on: false, [.failed(-25_200)])
            let key = LaunchKey(pid: pid, bundleID: "com.example.App\(pid)", launchMs: editorLaunchMs)
            #expect(live.lease.acquire(key, agent: "agt_cli") == .held)
            live.lease.release(key)
        }
        #expect(live.lease.keptKeys.count == 4)
        let before = live.flags.writes.count
        #expect(try live.capability(at: 0) == .opaque)
        #expect(live.flags.writes.count == before)
        #expect(live.probe.skipped == [.capFull])
    }

    @Test func stoppedBeforeTheProbeMeansNoWrite() throws {
        let rig = ProbeRig(.hidden)
        // A stop that lands after the walk but before the probe, driven through the probe directly.
        let walked = WalkResult(rows: [WalkRow(role: "AXWindow", label: "Main")])
        #expect(
            rig.probe.capability(
                agent: "agt_cli", pid: editorPID, walked: walked, privateMode: false, stopped: true)
                == .opaque)
        #expect(rig.flags.writes.isEmpty)
        #expect(rig.probe.skipped == [.stopped])
    }

    @Test func aStopDuringTheSetUndoesItAtOnce() throws {
        let rig = ProbeRig(.hidden)
        let latch = rig.latch
        rig.flags.onSet = { write in
            if write.on { _ = latch.trigger(reason: .manual) }
        }
        _ = try rig.result(at: 0)  // `respond` then drops the observation (stopped), as before F065
        #expect(rig.probe.skipped == [.stopped])
        #expect(rig.flags.writes == [.init(pid: editorPID, on: true), .init(pid: editorPID, on: false)])
        #expect(rig.journalBytes == nil)
        #expect(rig.flags.balanced)
    }

    @Test func aReusedPidIsNotWritten() throws {
        let rig = ProbeRig(.hidden)
        let workspace = Unchecked(value: rig.workspace)
        rig.flags.onSet = { _ in }
        // The probe reads the facts twice (key, then the identity re-check): change them in between.
        let walked = WalkResult(rows: [WalkRow(role: "AXWindow", label: "Main")])
        let probe = ElectronProbe(
            lease: rig.lease, backend: rig.flags, fs: rig.fs,
            appFacts: { pid in
                let app = workspace.value.apps.first { $0.pid == pid }
                workspace.value.apps = workspace.value.apps.map {
                    var next = $0
                    next.launchDate = editorLaunch + 5
                    return next
                }
                return app
            }, own: OwnApps(pids: [], bundleIDs: []), now: rig.clock.now)
        _ = probe.capability(
            agent: "agt_cli", pid: editorPID, walked: walked, privateMode: false, stopped: false)
        #expect(rig.flags.writes.isEmpty)
        #expect(probe.skipped == [.identity])
    }

    @Test func aRichFirstWalkMakesNoWrite() throws {
        let rig = ProbeRig(.rich)
        #expect(try rig.capability(at: 0) == .axRich)
        #expect(try rig.capability(at: 5) == .axRich)
        #expect(rig.flags.writes.isEmpty)
    }

    @Test func manyObservesOfOneAppSendOneTrue() throws {
        let rig = ProbeRig(.hidden, grows: .grown)
        for step in 0..<10 { _ = try rig.capability(at: Double(step) * 0.2) }
        #expect(rig.flags.trues() == 1)
    }

    @Test(arguments: [
        "", "agt_session", "agt_", "agent_x", "agt_a\n", "agt_" + String(repeating: "a", count: 65),
    ])
    func anInvalidAgentNeverHoldsTheFlag(_ agent: String) throws {
        let rig = ProbeRig(.hidden)
        #expect(!ElectronProbe.validAgent(agent))
        _ = try rig.capability(at: 0, agent: agent)
        #expect(rig.flags.writes.isEmpty)
        #expect(rig.probe.skipped == [.noAgent])
    }

    @Test func aValidAgentAndNoAgentAtAll() throws {
        #expect(ElectronProbe.validAgent("agt_cli"))
        #expect(ElectronProbe.validAgent("agt_" + String(repeating: "a", count: 64)))
        let none = ProbeRig(.hidden)
        _ = try none.capability(at: 0, agent: nil)
        #expect(none.flags.writes.isEmpty)
        let rig = ProbeRig(.hidden)
        _ = try rig.capability(at: 0, agent: "agt_cli")
        #expect(rig.flags.trues() == 1)
    }

    @Test func theOffSwitchStopsNewSetsOnly() throws {
        #expect(ElectronProbe.offSwitch(environment: ["HC_NO_AX_FLAG": "1"]))
        #expect(!ElectronProbe.offSwitch(environment: ["HC_NO_AX_FLAG": "true"]))
        #expect(!ElectronProbe.offSwitch(environment: [:]))
        let rig = ProbeRig(.hidden, offSwitch: true)
        #expect(try rig.capability(at: 0) == .opaque)
        #expect(rig.flags.writes.isEmpty)
        #expect(rig.probe.skipped == [.offSwitch])
    }
}
