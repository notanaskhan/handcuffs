import Darwin
import Foundation
import HCClient
import HCProtocol
import HCReach
import HCStop
import HCStopTestSupport
import Synchronization
import Testing

/// F053 security review L5a and L2 (the human's R1 decision: home comes back at the task's end or on ANY stop).
/// The stop gesture's own keys and click are not a takeover: user input that came no earlier than
/// `HoldSlot.stopGraceNs` before the stop is the gesture itself, so a stop release still restores home under the
/// restore step's own conditions. Input earlier than that, or a frontmost read naming another app, is a takeover
/// and is left alone. A `bring_back` (the task's end) still treats any input during the hold as a takeover.
/// The tap fires the stop before it calls the input hook (L2).
private func clientAppSource() -> String {
    URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Sources/HCClient/ClientApp.swift").path
}

@Suite(.serialized) struct StopRestoresHomeTests {
    private static let user: Int64 = 0
    private static let second: UInt64 = 1_000_000_000

    private static func slot() -> HoldSlot {
        let arming = LiveArming()
        let tag = ArmTag()
        _ = tag.setOnce(bfArmID)
        _ = arming.tryArm()
        let slot = HoldSlot(isLive: { arming.isLive }, armTag: tag)
        #expect(slot.store(heldRecord(), armID: bfArmID))
        return slot
    }

    @Test func inputWithinTheGraceBeforeAStopIsTheGesture() throws {
        let slot = Self.slot()
        slot.noteTakeover(atNs: 10 * Self.second)
        slot.noteTakeover(atNs: 10 * Self.second + Self.second / 2)
        let entry = try #require(slot.take())
        #expect(entry.movedAway(stoppedAtNs: 11 * Self.second) == false)
        #expect(entry.movedAway(stoppedAtNs: nil) == true)  // a bring_back still sees a takeover
    }

    @Test func inputLongBeforeTheStopIsATakeover() throws {
        let slot = Self.slot()
        slot.noteTakeover(atNs: 1 * Self.second)
        slot.noteTakeover(atNs: 10 * Self.second)  // the gesture, later: the earliest input decides
        let entry = try #require(slot.take())
        #expect(entry.movedAway(stoppedAtNs: 10 * Self.second + 1) == true)
    }

    @Test func aFrontmostSwitchIsAlwaysATakeover() throws {
        let slot = Self.slot()
        slot.noteFront(Int32(4321))
        let entry = try #require(slot.take())
        #expect(entry.movedAway(stoppedAtNs: 1) == true)
        #expect(entry.movedAway(stoppedAtNs: nil) == true)
    }

    @Test func noInputNoTakeover() throws {
        let entry = try #require(Self.slot().take())
        #expect(entry.movedAway(stoppedAtNs: 5) == false && entry.movedAway(stoppedAtNs: nil) == false)
    }

    @Test func actsAreStillRefusedAfterAnyInput() {
        let slot = Self.slot()
        slot.noteTakeover(atNs: Self.second)
        #expect(slot.movedAway)  // ActChecks row 7b: the next act is focus_changed
    }

    @Test func theGraceCoversTheDoubleEscWindow() {
        #expect(HoldSlot.stopGraceNs >= 1 * Self.second)
        #expect(HoldSlot.stopGraceNs <= 5 * Self.second)
    }

    @Test func aStopReleaseRestoresAfterTheGesture() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        let now = DispatchTime.now().uptimeNanoseconds
        rig.hold.noteTakeover(atNs: now)
        rig.service.abort(reason: .doubleEsc, atNs: now + Self.second / 2)
        #expect(rig.runner.releases.count == 1)
        #expect(rig.runner.releases.first?.movedAway == false)
    }

    @Test func aStopReleaseLeavesATakeoverAlone() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        let now = DispatchTime.now().uptimeNanoseconds
        rig.hold.noteTakeover(atNs: now)
        rig.service.abort(reason: .doubleEsc, atNs: now + 10 * Self.second)
        #expect(rig.runner.releases.first?.movedAway == true)
    }

    /// Re-check item 8: the grace is for the user's own stop gestures only (doubleEsc, the menu/button Stop).
    @Test func theMenuStopRestoresAfterTheGesture() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        let now = DispatchTime.now().uptimeNanoseconds
        rig.hold.noteTakeover(atNs: now)
        rig.service.abort(reason: .manual, atNs: now + Self.second)
        #expect(rig.runner.releases.first?.movedAway == false)
    }

    @Test(arguments: [StopReason.peerLost, .heartbeatMissed, .error, .signal, .brainStopped, .exit, .sleep])
    func otherEndsAfterRecentInputLeaveTheUserAlone(reason: StopReason) throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        let now = DispatchTime.now().uptimeNanoseconds
        rig.hold.noteTakeover(atNs: now)
        rig.service.abort(reason: reason, atNs: now + Self.second / 2)
        // a crash or disarm never activates home over the user's typing
        #expect(rig.runner.releases.first?.movedAway == true)
    }

    @Test func aDisarmAfterRecentInputLeavesTheUserAlone() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        rig.hold.noteTakeover()
        rig.service.abort()  // the after-disarm step passes no stop reason
        #expect(rig.runner.releases.first?.movedAway == true)
    }

    @Test func aStopWithNoInputStillRestores() throws {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        rig.service.abort(reason: .peerLost)
        #expect(rig.runner.releases.first?.movedAway == false)
    }

    @Test func clientAppPassesTheStopReason() throws {
        let code = try String(contentsOfFile: clientAppSource(), encoding: .utf8)
        #expect(code.contains("alsoAfterRelease: { reason in bringForward.abort(reason: reason) }"))
        #expect(code.contains("sessionGuard.attach(afterDisarm: { bringForward.abort() })"))
    }

    @Test func theTapFiresTheStopBeforeTheInputHook() {
        let tap = TapRig()
        let seen = Mutex<[Bool]>([])
        tap.monitor.onUserInput = { seen.withLock { $0.append(tap.latch.isStopped) } }
        tap.monitor.start()
        tap.doubleEsc()
        #expect(tap.waitForRelease())
        #expect(seen.withLock { $0 } == [false, true])  // the second Esc's hook runs after the stop fired
    }
}
