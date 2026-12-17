import Dispatch
import Foundation
import HCClient
import HCStop
import HCStopTestSupport
import Testing

/// F036 § 2.1: the client's one Live state (idle → armed → ended, never back) and its lock-free read.
@Suite struct LiveArmingTests {
    @Test func startsIdleAndNotLive() {
        let arming = LiveArming()
        #expect(arming.isIdle && !arming.isLive)
    }

    @Test func armsOnceThenEndsForGood() {
        let arming = LiveArming()
        #expect(arming.tryArm())
        #expect(arming.isLive && !arming.isIdle)
        #expect(!arming.tryArm())
        #expect(arming.end())
        #expect(!arming.isLive)
        #expect(!arming.end())
        #expect(!arming.tryArm())  // mutant (a): no re-arm after end()
        #expect(!arming.isLive)
    }

    @Test func endingBeforeArmingClosesItToo() {
        let arming = LiveArming()
        #expect(!arming.end())
        #expect(!arming.tryArm() && !arming.isLive && !arming.isIdle)
    }

    @Test func manyThreadsArmAtMostOnce() {
        let arming = LiveArming()
        let wins = Ledgerbook()
        DispatchQueue.concurrentPerform(iterations: 64) { _ in
            if arming.tryArm() { wins.add("won") }
        }
        #expect(wins.values == ["won"])
    }

    /// F035 security fix: the stop tap's poll (and the arm path's `armRefusal()`) may read `isLive` while it
    /// holds its own lock; the read takes none, so this can't deadlock. The `secureInput` closure runs inside
    /// `StopTapMonitor.health()`'s lock.
    @Test func isLiveFromInsideArmRefusalDoesNotBlock() {
        let arming = LiveArming()
        _ = arming.tryArm()
        let reads = Ledgerbook()
        let monitor = StopTapMonitor(
            backend: FakeTap(), latch: StopLatch(), onStop: { _ in }, endLive: {}, isLive: { arming.isLive },
            secureInput: {
                reads.add("\(arming.isLive)")
                return false
            }, timer: ManualTimer(), pause: { _ in })
        monitor.start()
        let done = DispatchSemaphore(value: 0)
        let thread = Thread {
            _ = monitor.armRefusal()
            _ = arming.isLive
            done.signal()
        }
        thread.start()
        #expect(done.wait(timeout: .now() + 10) == .success)  // a deadlock never ends; load only slows it
        #expect(reads.values == ["true"])  // read under the monitor's lock, inside the arm path's poll
    }
}
