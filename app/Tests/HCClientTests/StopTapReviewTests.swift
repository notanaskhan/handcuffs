import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCStop
import HCStopTestSupport
import Testing

/// F035 security review: Input Monitoring revoked mid-session (MEDIUM) and `isLive()` read outside the
/// monitor lock (LOW). FakeTap only.
@Suite(.serialized) struct StopTapReviewTests {
    // MARK: - MEDIUM: listen access revoked after the tap exists

    @Test func revokedListenAccessMakesTheTapUnhealthy() throws {
        let rig = TapRig()
        rig.monitor.start()
        #expect(rig.monitor.state() == .ok)
        rig.tap.access = false  // Input Monitoring turned off while the tap still reads enabled
        #expect(rig.monitor.state() == .unhealthy)
        #expect(rig.monitor.health() == .unhealthy(.noListenAccess))
        #expect(rig.monitor.capabilities().isEmpty)
        let refusal = try #require(rig.monitor.armRefusal())
        #expect(refusal.message.contains("Input Monitoring") && refusal.message.contains("Accessibility"))
        rig.tap.access = true
        #expect(rig.monitor.state() == .ok)
        #expect(!rig.latch.isStopped)  // Rehearsal: only reported
    }

    @Test func revokedListenAccessEndsLiveExactlyOnce() {
        let rig = TapRig()
        rig.isLive = true
        rig.monitor.start()
        rig.holdCmd()
        #expect(rig.monitor.state() == .ok)
        rig.tap.access = false
        for _ in 0..<10 { _ = rig.monitor.state() }
        #expect(rig.waitForRelease())
        rig.settle()
        #expect(rig.endLiveCount == 1)
        #expect(rig.stopSources == [.permissionLost])
        #expect(rig.latch.reason == .tapLost)
        #expect(rig.book.values.filter { $0.hasPrefix("up") } == ["up command 4242"])
    }

    @Test func everyPollAsksForListenAccessWithoutReEnabling() {
        let rig = TapRig()
        rig.monitor.start()
        let before = rig.tap.calls.filter { $0 == .preflight }.count
        for _ in 0..<5 { _ = rig.monitor.state() }
        #expect(rig.tap.calls.filter { $0 == .preflight }.count == before + 5)
        #expect(rig.enables == 0)
    }

    // MARK: - LOW: isLive() is read before the monitor lock

    @Test func anIsLiveThatTakesAnotherLockCannotDeadlockAPoll() {
        // Recursive, so the second thread may poll while holding it (an NSLock would deadlock on itself).
        let outer = NSRecursiveLock()
        let tap = FakeTap()
        let monitor = StopTapMonitor(
            backend: tap, latch: StopLatch(), onStop: { _ in }, endLive: {},
            isLive: { outer.withLock { false } }, secureInput: { true }, timer: ManualTimer(),
            pause: { _ in })
        monitor.start()
        let group = DispatchGroup()
        DispatchQueue.global().async(group: group) {
            // Secure input keeps the tap unhealthy, so every poll reads isLive().
            for _ in 0..<2_000 { _ = monitor.health() }  // monitor lock, then (if inside) `outer`
        }
        DispatchQueue.global().async(group: group) {
            for _ in 0..<2_000 { outer.withLock { _ = monitor.health() } }  // `outer`, then the monitor lock
        }
        #expect(group.wait(timeout: .now() + 10) == .success)
    }
}
