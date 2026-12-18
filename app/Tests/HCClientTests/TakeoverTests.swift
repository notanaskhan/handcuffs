import Darwin
import Foundation
import HCClient
import HCProtocol
import HCReach
import HCStop
import HCStopTestSupport
import Testing

/// F053 (contract docs/sprints/F053.md Rev 3 § 3.3, R5 option (a)): the listen-only stop tap marks a held
/// bring-forward as taken over on any user key down (not auto-repeat) or mouse down. Events this process posted
/// itself (its source pid is ours) never count. With no hold, nothing is marked.
@Suite(.serialized) struct TakeoverTests {
    private static let me = Int64(getpid())
    private static let user: Int64 = 0  // hardware events carry no app's pid

    /// The tap rig with the client's takeover hook, and a hold stored in a Live slot.
    private static func rig(holding: Bool = true) -> (TapRig, HoldSlot) {
        let tap = TapRig()
        let arming = LiveArming()
        let tag = ArmTag()
        _ = tag.setOnce(bfArmID)
        _ = arming.tryArm()
        let slot = HoldSlot(isLive: { arming.isLive }, armTag: tag)
        if holding { #expect(slot.store(heldRecord(), armID: bfArmID)) }
        tap.monitor.onUserInput = { slot.noteTakeover() }
        tap.monitor.start()
        return (tap, slot)
    }

    @Test func userKeyDownDuringHoldMarksMoved() {
        let (tap, slot) = Self.rig()
        tap.tap.deliver(.keyDown(KeyDown(keycode: 0, autorepeat: false, sourcePID: Self.user)))
        #expect(slot.movedAway)
        #expect(!tap.latch.isStopped)  // one key is no stop
    }

    @Test func userMouseDownDuringHoldMarksMoved() {
        let (tap, slot) = Self.rig()
        tap.tap.deliver(.mouseDown(sourcePID: Self.user))
        #expect(slot.movedAway)
    }

    @Test func ownPostedKeyIgnored() {
        let (tap, slot) = Self.rig()
        tap.tap.deliver(.keyDown(KeyDown(keycode: 0, autorepeat: false, sourcePID: Self.me)))
        tap.tap.deliver(.mouseDown(sourcePID: Self.me))
        #expect(!slot.movedAway)
    }

    @Test func autorepeatIgnored() {
        let (tap, slot) = Self.rig()
        tap.tap.deliver(.keyDown(KeyDown(keycode: 0, autorepeat: true, sourcePID: Self.user)))
        #expect(!slot.movedAway)
    }

    @Test func noHoldNoMark() {
        let (tap, slot) = Self.rig(holding: false)
        tap.tap.deliver(.keyDown(KeyDown(keycode: 0, autorepeat: false, sourcePID: Self.user)))
        #expect(!slot.movedAway)
        #expect(slot.store(heldRecord(), armID: bfArmID))
        #expect(!slot.movedAway)  // an earlier key never marks a later hold
    }

    @Test func theDoubleEscStillStopsAndCountsAsATakeover() {
        let (tap, slot) = Self.rig()
        tap.doubleEsc()
        #expect(tap.waitForRelease())
        #expect(tap.latch.reason == .doubleEsc)
        #expect(slot.movedAway)
    }
}
