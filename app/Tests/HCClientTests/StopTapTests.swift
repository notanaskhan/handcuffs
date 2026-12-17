import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCStop
import HCStopTestSupport
import Testing

/// F035 test steps 1–4 on the client (contract "Tap health", Rev 2 item 1). FakeTap only.
@Suite(.serialized) struct StopTapTests {
    static let createCalls: [FakeTap.Call] = [.preflight, .create(.listenOnlyKeyDown)]

    static func namesBothPermissions(_ refusal: StopTapRefusal?) -> Bool {
        guard let message = refusal?.message else { return false }
        return message.contains("Input Monitoring") && message.contains("Accessibility")
    }

    // MARK: - Step 1: creation fails → refused, naming both permissions

    @Test func creationFailureIsRetriedThreeTimesThenAbsent() {
        let rig = TapRig()
        rig.tap.createFails = true
        rig.monitor.start()
        #expect(rig.tap.calls == Self.createCalls + Self.createCalls + Self.createCalls)
        #expect(rig.pauses == [0.1, 0.1])
        #expect(StopTapMonitor.createAttempts == 3)
        #expect(StopTapMonitor.createRetryDelay == 0.1)
        #expect(rig.monitor.state() == .absent)
        #expect(rig.monitor.health() == .absent(.createFailed))
        #expect(rig.monitor.capabilities().isEmpty)
        #expect(Self.namesBothPermissions(rig.monitor.armRefusal()))
        #expect(!rig.latch.isStopped)
        #expect(rig.sent.isEmpty)
    }

    @Test func noListenAccessNeverCreatesATap() {
        let rig = TapRig()
        rig.tap.access = false
        rig.monitor.start()
        #expect(rig.tap.calls == [.preflight, .preflight, .preflight])
        #expect(rig.monitor.health() == .absent(.noListenAccess))
        #expect(rig.monitor.capabilities().isEmpty)
        #expect(Self.namesBothPermissions(rig.monitor.armRefusal()))
    }

    @Test func aTapThreadThatCannotAttachIsAbsent() {
        let rig = TapRig()
        rig.tap.threadFailsOnCreate = true
        rig.monitor.start()
        #expect(rig.monitor.state() == .absent)
        #expect(rig.tap.liveHandles.isEmpty)
        #expect(Self.namesBothPermissions(rig.monitor.armRefusal()))
    }

    @Test func creationThatSucceedsOnTheThirdTryIsOk() {
        let rig = TapRig()
        rig.tap.createFails = true
        let tap = rig.tap
        rig.onPause = { index in if index == 2 { tap.createFails = false } }
        rig.monitor.start()
        #expect(rig.pauses.count == 2)
        #expect(rig.monitor.state() == .ok)
        #expect(rig.monitor.capabilities() == [.stopTap])
        #expect(rig.monitor.armRefusal() == nil)
    }

    @Test func theOffSwitchCreatesNothingAndIsAbsent() {
        let rig = TapRig(backend: false)
        rig.monitor.start()
        #expect(rig.tap.calls.isEmpty)
        #expect(rig.monitor.health() == .absent(.off))
        #expect(rig.monitor.capabilities().isEmpty)
        #expect(Self.namesBothPermissions(rig.monitor.armRefusal()))
    }

    @Test func beforeStartTheTapIsAbsent() {
        let rig = TapRig()
        #expect(rig.monitor.state() == .absent)
        #expect(rig.tap.calls.isEmpty)
    }

    @Test func aSecondStartCreatesNothingMore() {
        let rig = TapRig()
        rig.monitor.start()
        rig.monitor.start()
        #expect(rig.tap.calls.filter { if case .create = $0 { true } else { false } }.count == 1)
        #expect(rig.monitor.state() == .ok)
    }

    @Test func theOffSwitchReadsOnlyTheExactValue() {
        #expect(StopTapMonitor.enabled(environment: [:]))
        #expect(!StopTapMonitor.enabled(environment: ["HC_STOP_TAP": "off"]))
        #expect(StopTapMonitor.enabled(environment: ["HC_STOP_TAP": "on"]))
        #expect(StopTapMonitor.enabled(environment: ["HC_STOP_TAP": ""]))
    }

    // MARK: - Step 2: a timeout notice is re-enabled and health stays ok

    @Test(arguments: [TapDisableReason.timeout, .userInput])
    func aDisabledNoticeIsReEnabledAndHealthStaysOk(_ reason: TapDisableReason) throws {
        let rig = TapRig()
        rig.isLive = true
        rig.monitor.start()
        let handle = try #require(rig.tap.liveHandles.first)
        rig.tap.disable(reason)
        #expect(rig.tap.calls.contains(.enable(handle)))
        #expect(rig.monitor.state() == .ok)
        rig.settle()
        #expect(rig.monitor.state() == .ok)
        #expect(!rig.latch.isStopped)
        #expect(rig.sent.isEmpty)
        #expect(rig.endLiveCount == 0)
    }

    @Test func aReEnableThatTakesOnTheNextPollRecovers() {
        let rig = TapRig()
        rig.monitor.start()
        rig.tap.enableTakes = false
        rig.tap.disable(.timeout)
        rig.settle()
        rig.tap.enableTakes = true
        #expect(rig.monitor.state() == .ok)
        // The failed count was reset: a later loss gets its full three tries again.
        rig.tap.enableTakes = false
        rig.tap.silentlyDisable()
        let before = rig.enables
        for _ in 0..<10 { _ = rig.monitor.state() }
        #expect(rig.enables - before == 3)
    }

    // MARK: - Step 3: stays disabled → unhealthy, bounded retries, Live ends once

    @Test func aTapThatStaysDisabledIsUnhealthyAfterThreeBoundedTries() {
        let rig = TapRig()
        rig.monitor.start()
        rig.tap.enableTakes = false
        rig.tap.disable(.timeout)
        rig.settle()
        for _ in 0..<10 { #expect(rig.monitor.state() == .unhealthy) }
        // One enable from the notice, then at most three from polls.
        #expect(rig.enables == 1 + StopTapMonitor.maxFailedReenables)
        #expect(StopTapMonitor.maxFailedReenables == 3)
        #expect(rig.monitor.health() == .unhealthy(.disabled))
        #expect(rig.monitor.capabilities().isEmpty)
        #expect(rig.monitor.armRefusal() != nil)
        // Given up for good: a tap seen enabled again is still unhealthy, with no more enables.
        rig.tap.enableTakes = true
        #expect(rig.monitor.state() == .unhealthy)
        #expect(rig.enables == 4)
    }

    @Test func threeThreadsPollingMakeAtMostThreeReEnables() {
        let rig = TapRig()
        rig.isLive = true
        rig.monitor.start()
        rig.tap.enableTakes = false
        rig.tap.disable(.timeout)
        DispatchQueue.concurrentPerform(iterations: 3) { _ in
            for _ in 0..<100 { _ = rig.monitor.state() }
        }
        rig.settle()
        #expect(rig.enables <= 1 + 3)
        let after = rig.enables
        for _ in 0..<10 { _ = rig.monitor.state() }
        #expect(rig.enables == after)
        #expect(rig.endLiveCount == 1)
        #expect(rig.stopSources == [.permissionLost])
        #expect(rig.latch.reason == .tapLost)
    }

    @Test(arguments: [0, 1, 2])
    func liveEndsOnceWhenTheTapIsLost(_ how: Int) {
        let rig = TapRig()
        rig.isLive = true
        rig.monitor.start()
        rig.holdCmd()
        rig.tap.enableTakes = false
        switch how {
        case 0: rig.tap.disable(.timeout)
        case 1: rig.tap.silentlyDisable()
        default: rig.tap.endRunLoopThread()
        }
        #expect(rig.monitor.state() == .unhealthy)
        #expect(rig.waitForRelease())
        for _ in 0..<5 { _ = rig.monitor.state() }
        rig.settle()
        #expect(rig.latch.reason == .tapLost)
        #expect(
            rig.afterDowns == [
                "up command 4242", "log hc-client: stopped: the stop gesture stopped working",
                "send permission_lost", "after tap_lost",
            ])
        #expect(rig.stopSources == [.permissionLost])
        #expect(rig.endLiveCount == 1)
    }

    @Test func theTimerTickAloneFindsALossAndEndsLive() {
        let rig = TapRig()
        rig.isLive = true
        rig.monitor.start()
        rig.tap.enableTakes = false
        rig.tap.silentlyDisable()
        rig.timer.fire()  // StopController's own 1 s check reports onTapLost → the monitor polls
        #expect(rig.waitForRelease())
        #expect(rig.stopSources == [.permissionLost])
    }

    // MARK: - Step 4: Rehearsal works without the tap

    @Test func rehearsalOnlyReportsABadTap() {
        for setup in 0..<3 {
            let rig = TapRig()
            if setup == 0 { rig.tap.createFails = true }
            rig.monitor.start()
            if setup == 1 {
                rig.tap.enableTakes = false
                rig.tap.disable(.timeout)
            }
            if setup == 2 { rig.isSecure = true }
            #expect(rig.monitor.state() != .ok)
            rig.settle()
            #expect(!rig.latch.isStopped)
            #expect(rig.sent.isEmpty)
            #expect(rig.endLiveCount == 0)
            #expect(rig.book.values.isEmpty)
        }
    }

    // MARK: - Secure Event Input

    @Test func secureInputIsUnhealthyAndSaysSo() throws {
        let rig = TapRig()
        rig.monitor.start()
        rig.isSecure = true
        #expect(rig.monitor.state() == .unhealthy)
        #expect(rig.monitor.health() == .unhealthy(.secureInput))
        let refusal = try #require(rig.monitor.armRefusal())
        #expect(refusal.message.contains("secure keyboard entry"))
        rig.isSecure = false
        #expect(rig.monitor.state() == .ok)
        #expect(rig.monitor.armRefusal() == nil)
    }

    @Test func secureInputDuringLiveEndsIt() {
        let rig = TapRig()
        rig.isLive = true
        rig.monitor.start()
        rig.isSecure = true
        _ = rig.monitor.state()
        #expect(rig.waitForRelease())
        #expect(rig.stopSources == [.permissionLost])
    }

    // MARK: - Refusal texts

    @Test func refusalTextsAreFixedAndNameWhereToFixIt() throws {
        let absent = try #require(StopTapMonitor.refusal(for: .absent(.createFailed)))
        #expect(absent.message.contains("quit and reopen"))
        #expect(Self.namesBothPermissions(absent))
        let disabled = try #require(StopTapMonitor.refusal(for: .unhealthy(.disabled)))
        #expect(Self.namesBothPermissions(disabled))
        #expect(StopTapMonitor.refusal(for: .ok) == nil)
        for health: StopTapHealth in [
            .absent(.off), .absent(.noListenAccess), .absent(.createFailed), .unhealthy(.disabled),
            .unhealthy(.secureInput),
        ] {
            let message = try #require(StopTapMonitor.refusal(for: health)).message
            #expect(message.hasPrefix("Live needs the stop gesture (Esc twice)"))
            #expect(health.wire != .ok)
        }
        #expect(StopTapHealth.ok.wire == .ok)
    }
}
