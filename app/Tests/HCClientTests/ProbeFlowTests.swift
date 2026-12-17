import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

@testable import HCClient

/// F065 test steps 1–3 and re-targeting (contract Rev 2 item 6), through `ObserveService` over fakes.
extension HCClientTests {
    // MARK: - Test step 1: the tree grows after the flag → ax_rich

    @Test func electronTreeThatGrowsAfterTheFlagIsRich() throws {
        let rig = ProbeRig(.hidden, grows: .grown)
        #expect(try rig.capability(at: 0) == .axPartial)
        #expect(rig.flags.writes == [.init(pid: editorPID, on: true)])
        #expect(
            rig.journalBytes
                == "{\"entries\":[{\"bundle_id\":\"com.example.Editor\",\"launch_ms\":\(editorLaunchMs),"
                + "\"pid\":5151}],\"v\":1,\"writer\":{\"pid\":777,\"start_ms\":1000}}")
        #expect(try rig.capability(at: 2.4) == .axPartial)
        #expect(rig.flags.writes.count == 1)
        guard case .observed(let body) = try rig.result(at: 2.5) else {
            Issue.record("not observed")
            return
        }
        #expect(body.capability == .axRich)
        #expect(body.truncated)
        #expect(rig.probe.state(editorKey) == .responsive)
        #expect(rig.flags.writes.count == 1)
        let wire = try HCMessage(id: HCMessage.makeID(), agent: "agt_cli", tsNs: 1, body: .observation(body))
            .encodeCanonical()
        #expect(String(decoding: wire, as: UTF8.self).contains("\"capability\":\"ax_rich\""))
    }

    @Test func theRecordIsWrittenBeforeTheTrue() throws {
        let rig = ProbeRig(.hidden, grows: .grown)
        let seen = Unchecked(value: rig)
        let recordedAtSet = LockedFlag()
        rig.flags.onSet = { write in
            if write.on { recordedAtSet.set(seen.value.journalBytes != nil) }
        }
        _ = try rig.capability(at: 0)
        #expect(recordedAtSet.value == true)
    }

    // MARK: - Test step 2: Granola-like → opaque, flag unset

    @Test func flagAcceptedButNoChangeIsOpaqueAndTheFlagGoesOff() throws {
        let rig = ProbeRig(.granola, grows: .granolaAfter)
        #expect(try rig.capability(at: 0) == .axPartial)
        #expect(try rig.capability(at: 2.5) == .axPartial)
        #expect(try rig.capability(at: 5.9) == .axPartial)
        #expect(rig.flags.falses() == 0)
        #expect(try rig.capability(at: 6.0) == .opaque)
        #expect(rig.flags.writes == [.init(pid: editorPID, on: true), .init(pid: editorPID, on: false)])
        #expect(rig.journalBytes == nil)
        #expect(rig.probe.state(editorKey) == .unresponsive)
        #expect(try rig.capability(at: 10) == .opaque)
        #expect(try rig.capability(at: 40) == .opaque)
        #expect(rig.flags.writes.count == 2)
        #expect(rig.flags.balanced)
    }

    @Test func aRelaunchedAppIsProbedAgain() throws {
        let rig = ProbeRig(.granola, grows: .granolaAfter)
        _ = try rig.capability(at: 0)
        _ = try rig.capability(at: 6.0)
        rig.workspace.apps = [
            RunningApp(
                pid: editorPID + 1, bundleID: editorID, name: "Editor", launchDate: editorLaunch + 60,
                bundlePath: editorPath)
        ]
        rig.workspace.windowsByPID = [
            editorPID + 1: [
                FakeWindow(
                    facts: WindowFacts(
                        ownerPID: editorPID + 1, onScreen: true, layer: 0,
                        bounds: Rect(x: 100, y: 100, w: 800, h: 600), alpha: 1.0))
            ]
        ]
        rig.fake.windows = [rig.first]
        #expect(try rig.capability(at: 7) == .axPartial)
        #expect(rig.flags.trues(editorPID + 1) == 1)
    }

    // MARK: - Test step 3: an empty editor while a file is open → ax_partial (finding 14)

    @Test(arguments: [
        (AXAttrValue.string(""), 800.0, 600.0, true, ObservationCapability.axPartial),
        (.missing, 800, 600, true, .axPartial),
        (.string("x"), 800, 600, true, .axRich),
        (.string(""), 800, 600, false, .axRich),
        (.string(""), 199, 600, true, .axRich),
        (.string(""), 800, 99, true, .axRich),
    ])
    func emptyEditorMakesAResponsiveTreePartial(
        _ value: AXAttrValue, _ width: Double, _ height: Double, _ editable: Bool,
        _ expected: ObservationCapability
    ) throws {
        var grown = TreeSpec.grown
        grown.editor = (value, width, height, editable)
        let rig = ProbeRig(.hidden, grows: grown)
        _ = try rig.capability(at: 0)
        #expect(try rig.capability(at: 2.5) == expected)
    }

    // MARK: - Re-targeting (Rev 2 item 6)

    @Test func switchAwayAndBackTakesANewLease() throws {
        let other = RunningApp(
            pid: 6161, bundleID: "com.example.Other", name: "Other", launchDate: editorLaunch)
        let rig = ProbeRig(
            .hidden, grows: .grown,
            apps: [
                RunningApp(
                    pid: editorPID, bundleID: editorID, name: "Editor", launchDate: editorLaunch,
                    bundlePath: editorPath),
                other,
            ])
        rig.flags.onSet = { _ in }  // the tree stays hidden until we say so
        #expect(try rig.capability(at: 0) == .axPartial)
        _ = try rig.result(at: 1, bundle: "com.example.Other")
        #expect(rig.flags.falses(editorPID) == 1)
        #expect(try rig.capability(at: 1.5) == .axPartial)
        #expect(rig.flags.trues(editorPID) == 2)
        rig.fake.windows = [rig.second!]
        #expect(try rig.capability(at: 4.0) == .axRich)
        _ = try rig.result(at: 5, bundle: "com.example.Other")
        #expect(rig.flags.balanced)
    }

    @Test func releasedByIdleThenBackWithTheTreeGoneTakesANewLease() throws {
        let rig = ProbeRig(.hidden, grows: .grown)
        _ = try rig.capability(at: 0)
        #expect(try rig.capability(at: 2.5) == .axRich)
        rig.clock.set(32.5)
        rig.lease.tick()
        #expect(rig.flags.falses() == 1)
        rig.fake.windows = [rig.first]
        #expect(try rig.capability(at: 40) == .axPartial)
        #expect(rig.flags.trues() == 2)
        rig.lease.releaseAll(.manual)
        #expect(rig.flags.balanced)
    }

    @Test func releasedByIdleThenBackWithTheTreeStillRichMakesNoWrite() throws {
        let rig = ProbeRig(.hidden, grows: .grown)
        _ = try rig.capability(at: 0)
        #expect(try rig.capability(at: 2.5) == .axRich)
        rig.clock.set(32.5)
        rig.lease.tick()
        #expect(try rig.capability(at: 40) == .axRich)
        #expect(rig.flags.writes.count == 2)
        #expect(rig.flags.balanced)
    }
}

/// A Bool set from a `@Sendable` closure.
final class LockedFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: Bool?
    func set(_ value: Bool) { lock.withLock { stored = value } }
    var value: Bool? { lock.withLock { stored } }
}
