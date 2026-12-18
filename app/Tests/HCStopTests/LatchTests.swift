import Foundation
import HCProtocol
import HCStop
import HCStopTestSupport
import Testing

/// The stop latch and the stop ordering (contract: StopLatch, Rev 2 items 1 and 3).
extension HCStopTests {
    @Test func latchStartsClear() {
        let latch = StopLatch()
        #expect(!latch.isStopped)
        #expect(latch.checkAct() == nil)
        #expect(latch.reason == nil)
    }

    @Test func triggerIsIdempotentAndTrueOnlyTheFirstTime() {
        let latch = StopLatch()
        #expect(latch.trigger(reason: .doubleEsc))
        #expect(!latch.trigger(reason: .manual))
        #expect(!latch.trigger(reason: .doubleEsc))
        #expect(latch.isStopped)
        #expect(latch.reason == .doubleEsc)
    }

    @Test func checkActReturnsStoppedEveryTimeAfterAStop() {
        let latch = StopLatch()
        latch.trigger(reason: .doubleEsc)
        for _ in 0..<100 {
            #expect(latch.checkAct() == RefusalReason.stopped)
        }
    }

    @Test func checkActIsStoppedFromConcurrentCallers() {
        let latch = StopLatch()
        latch.trigger(reason: .doubleEsc)
        let results = Recorder<RefusalReason?>()
        DispatchQueue.concurrentPerform(iterations: 500) { _ in results.append(latch.checkAct()) }
        #expect(results.values.count == 500)
        #expect(results.values.allSatisfy { $0 == .stopped })
    }

    @Test func concurrentTriggersWinExactlyOnce() {
        let latch = StopLatch()
        let wins = Recorder<Bool>()
        DispatchQueue.concurrentPerform(iterations: 500) { i in
            wins.append(latch.trigger(reason: i.isMultiple(of: 2) ? .doubleEsc : .manual))
        }
        #expect(wins.values.filter { $0 }.count == 1)
        #expect(latch.checkAct() == .stopped)
    }

    @Test func onlyResetClearsTheLatch() {
        let latch = StopLatch()
        latch.trigger(reason: .manual)
        #expect(latch.checkAct() == .stopped)
        latch.reset()
        #expect(!latch.isStopped)
        #expect(latch.checkAct() == nil)
        #expect(latch.trigger(reason: .doubleEsc))
    }

    @Test func latchIsSetBeforeOnStopIsEntered() throws {
        let seen = Recorder<Bool>()
        let rig = Rig(onStop: { latch in seen.append(latch.isStopped) })
        try rig.controller.start()
        rig.escs(at: [0, 0.5])
        #expect(rig.waitForStops(1) == 1)
        #expect(seen.values == [true])
    }

    @Test func onStopRunsExactlyOnceForRepeatedTriggers() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.escs(at: [0, 0.2])
        rig.escs(at: [0.4, 0.6])
        rig.controller.triggerStop(reason: .manual)
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForStops(1) == 1)
        #expect(rig.stops.values == [.doubleEsc])
    }

    @Test func manualTriggerSetsLatchAndCallsOnStop() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.controller.latch.checkAct() == .stopped)
        #expect(rig.waitForStops(1) == 1)
        #expect(rig.stops.values == [.manual])
    }

    /// `onStop` really blocks until the test releases it, and only after the test has seen the tap
    /// delivery return with the latch already set. A synchronous `onStop` would hold the delivery
    /// until the 2 s timeout, and the flag it reads would still be unset.
    @Test func slowOnStopDoesNotDelayTrigger() throws {
        let release = DispatchSemaphore(value: 0)
        let entered = DispatchSemaphore(value: 0)
        let deliveryReturned = Flag()
        let sawReturnBeforeRelease = Recorder<Bool>()
        let rig = Rig(onStop: { _ in
            entered.signal()
            let released = release.wait(timeout: .now() + 2) == .success
            sawReturnBeforeRelease.append(released && deliveryReturned.isSet)
        })
        try rig.controller.start()
        let start = Date()
        rig.escs(at: [0, 0.3])
        let elapsed = Date().timeIntervalSince(start)
        deliveryReturned.set()
        #expect(rig.controller.latch.isStopped)
        #expect(rig.controller.latch.checkAct() == .stopped)
        #expect(elapsed < 1.0)
        #expect(entered.wait(timeout: .now() + 2) == .success)
        release.signal()
        #expect(rig.waitForStops(1) == 1)
        #expect(sawReturnBeforeRelease.values == [true])
    }
}

/// F069 Rev 2.1 R2.1.3 (M32): trigger observers run once, for the winning trigger, outside the latch's lock.
@Suite struct LatchObserverTests {
    @Test func observerReadsTheLatchWithoutDeadlock() {
        let latch = StopLatch()
        let seen = Recorder<String>()
        latch.onTrigger { reason in
            seen.append("\(reason.rawValue) stopped=\(latch.isStopped) \(latch.reason?.rawValue ?? "-")")
        }
        let done = DispatchSemaphore(value: 0)
        DispatchQueue(label: "test.latch").async {
            latch.trigger(reason: .doubleEsc)
            done.signal()
        }
        #expect(done.wait(timeout: .now() + 1) == .success)
        #expect(seen.values == ["double_esc stopped=true double_esc"])
    }

    @Test func onlyTheWinningTriggerRunsThem() {
        let latch = StopLatch()
        let seen = Recorder<StopReason>()
        latch.onTrigger { seen.append($0) }
        latch.onTrigger { seen.append($0) }
        #expect(latch.trigger(reason: .manual))
        #expect(!latch.trigger(reason: .signal))
        #expect(seen.values == [.manual, .manual])
    }
}
