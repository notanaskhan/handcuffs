import Foundation
import HCStop
import HCStopTestSupport
import Testing

/// F035: `StopController.reenable()`, the one re-enable a health poll may try (contract "Tap health").
extension HCStopTests {
    @Test func reenableWithoutATapIsFalseAndCallsNothing() {
        let rig = Rig()
        #expect(!rig.controller.reenable())
        #expect(rig.tap.calls.isEmpty)
    }

    @Test func reenableAfterADisableThatTakesIsTrue() throws {
        let rig = Rig()
        try rig.controller.start()
        let handle = try #require(rig.tap.liveHandles.first)
        rig.tap.silentlyDisable()
        #expect(!rig.controller.checkHealth())
        let before = rig.tap.calls.count
        #expect(rig.controller.reenable())
        #expect(Array(rig.tap.calls[before...]) == [.enable(handle), .isEnabled(handle)])
        #expect(rig.controller.checkHealth())
    }

    @Test func reenableThatDoesNotTakeIsFalse() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.enableTakes = false
        rig.tap.silentlyDisable()
        #expect(!rig.controller.reenable())
        #expect(!rig.controller.checkHealth())
    }

    @Test func reenableCannotReviveADeadRunLoopThread() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.endRunLoopThread()
        #expect(!rig.controller.reenable())
        #expect(!rig.controller.checkHealth())
    }

    @Test func reenableNeverTouchesTheLatch() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.silentlyDisable()
        _ = rig.controller.reenable()
        #expect(!rig.controller.latch.isStopped)
        #expect(rig.stops.values.isEmpty)
    }

    @Test func tapLostIsALocalLogCode() {
        #expect(StopReason.tapLost.rawValue == "tap_lost")
    }
}
