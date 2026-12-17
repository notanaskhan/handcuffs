import Darwin
import Testing

@testable import HCAppCore

/// F101 test step 4 on fakes (§ 0.4, Rev 2 R10, Rev 3): the brain's group is gone when the app quits; the reply
/// comes exactly once, at the latest at the cap; never a respawn.
@Suite struct QuitSequenceTests {
    @Test func aHealthyQuitSendsNoSignalAndRepliesWhenTheGroupIsGone() {
        let rig = Rig()
        rig.ready()
        rig.log.clear()
        rig.quit()
        #expect(rig.log.all == ["stop-byte", "channel bye", "shutdown"])
        rig.scheduler.advance(0.3)
        rig.launcher.exit(501)  // the brain ends on EOF; EPERM after its exit = gone
        #expect(rig.replies == 1)
        #expect(!rig.log.all.contains { $0.hasPrefix("signal") })
        rig.scheduler.advance(10)
        #expect(rig.replies == 1 && rig.launcher.specs.count == 1)  // M37: never a respawn
    }

    @Test func aHungBrainIsTermedThenKilledAndTheReplyStillComes() {
        let rig = Rig()
        rig.ready()
        rig.group.obeys = [SIGKILL]
        rig.quit()
        rig.scheduler.advance(1.49)
        #expect(!rig.log.all.contains { $0.hasPrefix("signal") })
        rig.scheduler.advance(0.01)
        #expect(rig.log.all.contains("signal TERM 501"))
        rig.scheduler.advance(0.5)
        #expect(rig.log.all.contains("signal KILL 501"))  // M9
        #expect(rig.replies == 1)
        #expect(rig.group.reaped == [501])
    }

    @Test func aBrainThatIgnoresEvenKillStillGetsTheReplyAtTheCap() {  // M11
        let rig = Rig()
        rig.ready()
        rig.group.obeys = []
        rig.quit()
        rig.scheduler.advance(2.6)
        #expect(rig.replies == 1)
    }

    @Test func quitDuringAStopWatchdogMergesIntoOneTimeline() {
        let rig = Rig()
        rig.ready()
        rig.group.obeys = [SIGKILL]
        rig.host.stop()
        rig.scheduler.advance(1.0)  // the stop's TERM is due at 2.0; the quit's would be at 2.5
        rig.quit()
        #expect(rig.launcher.stop.writes == 1)  // the byte isn't written twice
        #expect(rig.launcher.channel.sent == [.stop, .bye])
        rig.scheduler.advance(1.0)
        #expect(rig.log.all.filter { $0.hasPrefix("signal") } == ["signal TERM 501"])  // the earlier deadline
        rig.scheduler.advance(0.5)
        #expect(rig.log.all.filter { $0.hasPrefix("signal") } == ["signal TERM 501", "signal KILL 501"])
        rig.scheduler.advance(5)
        #expect(rig.replies == 1)
        #expect(rig.launcher.specs.count == 1)
    }

    @Test func quitWhileStartingRunsTheFullSequence() {
        let rig = Rig()
        rig.host.start()
        rig.quit()
        #expect(rig.launcher.stop.writes == 1 && rig.launcher.channel.sent == [.bye])
        rig.launcher.exit(501)
        #expect(rig.replies == 1)
    }

    @Test func quitWhileFailedRepliesAtOnceWithNoSignals() {
        let rig = Rig()
        rig.located = .failure(.missing)
        rig.host.start()
        rig.quit()
        #expect(rig.replies == 1 && rig.log.all.isEmpty)
    }

    @Test func quitDuringExit7BackoffCancelsTheRetry() {
        let rig = Rig()
        rig.host.start()
        rig.launcher.exit(501, code: 7)
        rig.quit()
        #expect(rig.replies == 1)
        rig.scheduler.advance(30)
        #expect(rig.launcher.specs.count == 1)
    }

    @Test func aSecondQuitDoesNothing() {
        let rig = Rig()
        rig.ready()
        rig.quit()
        rig.quit()
        rig.launcher.exit(501)
        #expect(rig.replies == 1)
    }
}
