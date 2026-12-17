import Foundation
import HCStop
import HCStopTestSupport
import Testing

/// Tap creation, health and teardown (contract: StopController, Rev 2 items 4 and 5).
extension HCStopTests {
    @Test func tapIsCreatedListenOnly() throws {
        let rig = Rig()
        try rig.controller.start()
        let creates = rig.tap.calls.compactMap { call -> TapOptions? in
            if case .create(let options) = call { return options }
            return nil
        }
        #expect(creates == [TapOptions(listenOnly: true)])
        #expect(TapOptions.listenOnlyKeyDown.listenOnly)
        #expect(rig.tap.calls.first == .preflight)
    }

    @Test func noListenAccessIsTapUnavailableAndCreatesNoTap() {
        let rig = Rig()
        rig.tap.access = false
        #expect(throws: StopError.tapUnavailable) { try rig.controller.start() }
        #expect(!rig.tap.calls.contains { if case .create = $0 { true } else { false } })
        #expect(!rig.timer.isRunning)
    }

    @Test func tapCreationFailureIsTapUnavailable() {
        let rig = Rig()
        rig.tap.createFails = true
        #expect(throws: StopError.tapUnavailable) { try rig.controller.start() }
        #expect(rig.tap.liveHandles.isEmpty)
        #expect(!rig.timer.isRunning)
    }

    @Test func healthTimerStartsAtOneSecond() throws {
        let rig = Rig()
        try rig.controller.start()
        #expect(rig.timer.isRunning)
        #expect(rig.timer.interval == 1.0)
    }

    @Test func tapDisabledByTimeoutIsReEnabledAndChecked() throws {
        let rig = Rig()
        try rig.controller.start()
        let handle = try #require(rig.tap.liveHandles.first)
        rig.tap.disable(.timeout)
        let calls = rig.tap.calls
        let enable = try #require(calls.lastIndex(of: .enable(handle)))
        #expect(calls[(enable + 1)...].contains(.isEnabled(handle)))
        #expect(rig.tap.isEnabled(handle))
        #expect(!rig.waitForLoss(within: 0.3))
    }

    @Test func tapDisabledByUserInputIsReEnabled() throws {
        let rig = Rig()
        try rig.controller.start()
        let handle = try #require(rig.tap.liveHandles.first)
        rig.tap.disable(.userInput)
        #expect(rig.tap.calls.contains(.enable(handle)))
        #expect(rig.tap.isEnabled(handle))
    }

    @Test func disabledNoticesNeverReachTheDetector() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.deliver(.disabled(.timeout))
        rig.tap.deliver(.disabled(.userInput))
        rig.tap.deliver(.disabled(.timeout))
        #expect(!rig.controller.latch.isStopped)
        // A disabled notice between two Escs neither counts as an Esc nor breaks the pair.
        rig.escs(at: [0])
        rig.tap.deliver(.disabled(.timeout))
        rig.escs(at: [0.2])
        #expect(rig.controller.latch.isStopped)
    }

    @Test func reEnableThatFailsReportsTapLostOnce() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.enableTakes = false
        rig.tap.disable(.timeout)
        #expect(rig.waitForLoss())
        rig.tap.disable(.userInput)
        rig.timer.fire()
        #expect(!rig.waitForLoss(within: 0.3))
        #expect(rig.losses.values.count == 1)
    }

    @Test func silentlyDisabledTapIsLostOnTheNextHealthCheck() throws {
        let rig = Rig()
        try rig.controller.start()
        #expect(rig.controller.checkHealth())
        rig.tap.silentlyDisable()
        rig.timer.fire()
        #expect(rig.waitForLoss())
        #expect(!rig.controller.checkHealth())
        #expect(rig.losses.values.count == 1)
    }

    @Test func tapLostNeverClearsTheLatch() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.escs(at: [0, 0.1])
        #expect(rig.waitForStops(1) == 1)
        rig.tap.silentlyDisable()
        rig.timer.fire()
        #expect(rig.waitForLoss())
        #expect(rig.losses.values == [true])
        #expect(rig.controller.latch.checkAct() == .stopped)
    }

    @Test func tapLostDoesNotItselfStop() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.silentlyDisable()
        rig.timer.fire()
        #expect(rig.waitForLoss())
        #expect(rig.losses.values == [false])
    }

    @Test func shutdownInvalidatesTheTapAndCancelsTheTimer() throws {
        let rig = Rig()
        try rig.controller.start()
        let handle = try #require(rig.tap.liveHandles.first)
        rig.controller.shutdown()
        #expect(rig.tap.calls.contains(.invalidate(handle)))
        #expect(rig.tap.liveHandles.isEmpty)
        #expect(rig.timer.cancelled)
        rig.escs(at: [0, 0.1])
        #expect(!rig.controller.latch.isStopped)
        #expect(!rig.waitForLoss(within: 0.3))
    }

    @Test func shutdownKeepsTheLatch() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.escs(at: [0, 0.1])
        rig.controller.shutdown()
        #expect(rig.controller.latch.checkAct() == .stopped)
    }
}
