import Darwin
import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCStop
import Testing

/// F053 (contract docs/sprints/F053.md Rev 3 § 3.2): the client restores a held bring-forward on its own, on
/// every end of Live: each stop (brain, double-Esc, the F101 app stop line), a signal exit, peer loss, the
/// sleep gap, and a disarm. Wired as in `ClientApp`: the guard's after-release and after-disarm steps call
/// `BringForwardService.abort()`. Exactly one restore per hold, whatever comes first or twice.
@Suite(.serialized) struct SessionGuardBringBackTests {
    /// A tap rig whose guard is wired to a bring-forward handler holding Notes in front.
    private static func wired() throws -> (TapRig, BringRig) {
        let tap = TapRig()
        let bring = BringRig(runner: .holding())
        #expect(bring.reply(try bringMessage())?.status == .ok)
        #expect(bring.hold.isHolding)
        let service = bring.service!
        let after = tap.afterRelease
        tap.guardian.attach(afterRelease: { reason in
            service.abort(reason: reason)
            after.signal()
        })
        tap.guardian.attach(afterDisarm: { service.abort() })
        tap.monitor.start()
        return (tap, bring)
    }

    /// Runs `body` off the guard queue (as the bridge, signal and tap queues are), then drains the guard queue.
    private static func offGuard(_ tap: TapRig, _ body: @escaping @Sendable () -> Void) {
        let done = DispatchSemaphore(value: 0)
        DispatchQueue(label: "test.off-guard").async {
            body()
            done.signal()
        }
        done.wait()
        tap.guardian.queue.sync {}
    }

    private static func expectOneRelease(_ bring: BringRig) {
        #expect(bring.runner.releases.count == 1)
        #expect(!bring.hold.isHolding)
    }

    @Test func brainStopReleases() throws {
        let (tap, bring) = try Self.wired()
        Self.offGuard(tap) { tap.guardian.stop(.brainStopped) }
        #expect(tap.waitForRelease())
        Self.expectOneRelease(bring)
        #expect(bring.runner.aborts == 1)
    }

    @Test func doubleEscReleases() throws {
        let (tap, bring) = try Self.wired()
        tap.doubleEsc()
        #expect(tap.waitForRelease())
        Self.expectOneRelease(bring)
    }

    @Test func appStopLineReleasesOnce() throws {
        let (tap, bring) = try Self.wired()
        StopPathTests.viaTheMenu(tap)
        #expect(tap.waitForRelease())
        Self.expectOneRelease(bring)
    }

    @Test func signalExitReleasesOnce() throws {
        let (tap, bring) = try Self.wired()
        // ClientApp's ExitSignals handler: `sessionGuard.leave(ExitSignals.exitCode(signal), reason: .signal)`.
        Self.offGuard(tap) { tap.guardian.leave(ExitSignals.exitCode(SIGINT), reason: .signal) }
        Self.expectOneRelease(bring)
        #expect(tap.book.values.contains("exit \(128 + SIGINT)"))
    }

    @Test func peerLossReleases() throws {
        let (tap, bring) = try Self.wired()
        Self.offGuard(tap) { tap.guardian.peerLost(.heartbeatMissed) }
        Self.expectOneRelease(bring)
    }

    @Test func sleepGapLiveEndReleases() throws {
        let (tap, bring) = try Self.wired()
        Self.offGuard(tap) { tap.guardian.stop(.sleep) }  // ActPath's and the ladder's onSleep
        #expect(tap.waitForRelease())
        Self.expectOneRelease(bring)
    }

    @Test func disarmReleases() throws {
        let (tap, bring) = try Self.wired()
        Self.offGuard(tap) { tap.guardian.disarmed() }
        Self.expectOneRelease(bring)
        #expect(!tap.latch.isStopped)  // a disarm is no stop
    }

    @Test func aDisarmThenAStopStillReleasesOnce() throws {
        let (tap, bring) = try Self.wired()
        Self.offGuard(tap) { tap.guardian.disarmed() }
        Self.offGuard(tap) { tap.guardian.stop(.manual) }
        #expect(tap.waitForRelease())
        Self.expectOneRelease(bring)
    }

    @Test func clientAppWiresEveryReleasePath() throws {
        let code = LifecycleGuardrailTests.stripComments(
            try ClientPaths.read(ClientPaths.sources.appendingPathComponent("ClientApp.swift")))
        #expect(code.contains("alsoAfterRelease: { reason in bringForward.abort(reason: reason) }"))
        #expect(code.contains("sessionGuard.attach(afterDisarm: { bringForward.abort() })"))
        #expect(code.contains("monitor.onUserInput = { holdSlot.noteTakeover() }"))
        #expect(code.contains("disarmed: { sessionGuard.disarmed() }"))
    }
}
