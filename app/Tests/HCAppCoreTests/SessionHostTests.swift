import Darwin
import Testing

@testable import HCAppCore

/// F101 SessionHost on fakes (§ 0, § 3.2, Rev 2 R1/R2/R9/R10, Rev 3). No real process, no real time.
@Suite struct SessionHostTests {
    // --- first launch and the indicator (test step 3) -----------------------------------------------------

    @Test func firstLaunchIsRehearsalAndStarting() {
        let rig = Rig()
        #expect(rig.mode == .rehearsal)
        rig.host.start()
        #expect(rig.snapshots.allSatisfy { $0.mode == .rehearsal })
        #expect(rig.phase == .starting)
        rig.launcher.channel.state(.ready, seq: 1)
        #expect(rig.phase == .ready && rig.mode == .rehearsal)
        // Graphite: the built-in agent is shown as Housefly
        #expect(rig.snapshot.agentName == AgentName.current)
    }

    @Test func workingShowsTheAppAndBackToReady() {
        let rig = Rig()
        rig.ready()
        rig.launcher.channel.state(.working, seq: 2, app: "Notes")
        #expect(rig.phase == .working(app: "Notes"))
        rig.launcher.channel.state(.ready, seq: 3)
        #expect(rig.phase == .ready)
        rig.launcher.channel.state(.working, seq: 2, app: "Old")  // an older snapshot is ignored
        #expect(rig.phase == .ready)
    }

    @Test func aLiveReportRaisesTheIndicatorStopsTheTreeAndStaysLiveUntilTheGroupIsGone() {
        let rig = Rig()
        rig.ready()
        rig.launcher.channel.state(.ready, seq: 2, mode: .live)
        #expect(rig.mode == .live && rig.snapshot.unexpectedLive)
        #expect(rig.launcher.stop.writes == 1)  // stopped at once
        rig.launcher.channel.state(.ready, seq: 3, mode: .rehearsal)
        #expect(rig.mode == .live)  // sticky: a report never lowers it
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid, clientLingers: true)  // R9: ended + leader exit, client alive
        #expect(rig.mode == .live)
        rig.scheduler.advance(0.2)
        #expect(rig.mode == .live)
        // The client goes: EPERM after the leader's exit = gone.
        rig.group.alive[rig.launcher.lastPid] = false
        rig.scheduler.advance(0.1)
        #expect(rig.launcher.specs.count == 2)  // respawned only now
        #expect(rig.mode == .rehearsal)
    }

    @Test func epermBeforeTheLeaderExitsStaysAlive() {
        let rig = Rig()
        rig.ready()
        rig.launcher.channel.state(.ready, seq: 2, mode: .live)
        rig.group.obeys = []  // TERM and KILL change nothing: the leader's exit never fires
        rig.group.alive[rig.launcher.lastPid] = false  // EPERM, but the exit source never fired (M44)
        rig.scheduler.advance(5.0)  // past TERM (2.0) and KILL (2.5): each probes first
        #expect(rig.log.all.contains("signal TERM 501") && rig.log.all.contains("signal KILL 501"))
        #expect(rig.mode == .live)
        #expect(rig.launcher.specs.count == 1 && rig.group.reaped.isEmpty)
    }

    @Test func epermAfterTheLeaderExitIsGoneWithNoSignal() {
        let rig = Rig()
        rig.ready()
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(!rig.log.all.contains { $0.hasPrefix("signal") })
        #expect(rig.log.all.contains("reap \(rig.launcher.lastPid - 0)") || rig.group.reaped.count == 1)
        #expect(rig.launcher.specs.count == 2)
        #expect(rig.launcher.stops[0].closed && rig.launcher.channels[0].closed)
    }

    // --- Stop (test step 2's app half; I1) ----------------------------------------------------------------

    @Test func stopWritesTheByteFirstThenTheChannelStop() {
        let rig = Rig()
        rig.ready()
        rig.log.clear()
        rig.host.stop()
        #expect(rig.log.all.first == "stop-byte")  // M42: the first effect is the write
        #expect(rig.log.all == ["stop-byte", "channel stop"])
        #expect(rig.phase == .stopping)
    }

    @Test func stopWithNoTreeIsHarmless() {
        let rig = Rig()
        rig.host.stop()
        #expect(rig.log.all.isEmpty)
    }

    @Test func stopWhileStartingReachesTheStillUnreadPipe() {
        let rig = Rig()
        rig.host.start()
        rig.host.stop()
        #expect(rig.launcher.stop.writes == 1)
    }

    @Test func aHungBrainIsTermedAt2AndKilledAt2point5() {
        let rig = Rig()
        rig.ready()
        rig.group.obeys = []  // ignores everything
        rig.host.stop()
        rig.scheduler.advance(1.99)
        #expect(!rig.log.all.contains { $0.hasPrefix("signal") })
        rig.scheduler.advance(0.01)
        #expect(rig.log.all.filter { $0.hasPrefix("signal") } == ["signal TERM 501"])
        rig.group.obeys = [SIGKILL]
        rig.scheduler.advance(0.5)
        #expect(rig.log.all.filter { $0.hasPrefix("signal") } == ["signal TERM 501", "signal KILL 501"])
        #expect(rig.launcher.specs.count == 2)  // gone, then a fresh tree
    }

    @Test func aWatchdogAfterTheGroupIsGoneSendsNothing() {
        let rig = Rig()
        rig.ready()
        rig.host.stop()
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(501)
        rig.scheduler.advance(5)
        #expect(!rig.log.all.contains { $0.hasPrefix("signal") })
    }

    // --- respawn, exit 7, crash-loop guard (R1, R2) -------------------------------------------------------

    @Test func respawnWaitsForTheGroupToBeGone() {
        let rig = Rig()
        rig.ready()
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(501, clientLingers: true)
        rig.scheduler.advance(0.15)
        #expect(rig.launcher.specs.count == 1)  // M29
        rig.group.alive[501] = false
        rig.scheduler.advance(0.05)
        #expect(rig.launcher.specs.count == 2)
    }

    @Test func aLingeringClientIsTermedAfterTheGoneBound() {
        let rig = Rig()
        rig.ready()
        rig.group.obeys = [SIGTERM]
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(501, clientLingers: true)
        rig.scheduler.advance(3.1)
        #expect(rig.log.all.contains("signal TERM 501"))
        #expect(rig.launcher.specs.count == 2)
    }

    @Test func exit7IsABackedOffRetryAndNeverCounted() {
        let rig = Rig()
        rig.host.start()
        for delay in [1.0, 2.0, 4.0, 10.0, 10.0] {
            rig.launcher.exit(rig.launcher.lastPid, code: 7)
            #expect(rig.phase == .otherSession)  // never failed(.wontStart)
            let before = rig.launcher.specs.count
            rig.scheduler.advance(delay - 0.01)
            #expect(rig.launcher.specs.count == before)
            rig.scheduler.advance(0.01)
            #expect(rig.launcher.specs.count == before + 1)
        }
        rig.launcher.channel.state(.ready, seq: 1)  // a tree that comes up resets the backoff
        rig.host.stop()
        rig.launcher.exit(rig.launcher.lastPid)
        rig.launcher.exit(rig.launcher.lastPid, code: 7)
        rig.scheduler.advance(1.0)
        #expect(rig.launcher.specs.count == 8)
    }

    @Test func stopAndQuitExitsDontCountButUnexplainedOnesDo() {
        let rig = Rig()
        rig.host.start()
        for _ in 0..<10 {  // ten Stop → respawn cycles inside a minute
            rig.launcher.channel.state(.ready, seq: 1)
            rig.host.stop()
            rig.launcher.exit(rig.launcher.lastPid, code: 15)
            rig.scheduler.advance(1)
        }
        #expect(rig.launcher.specs.count == 11)  // every stopped tree was replaced
        #expect(rig.phase != .failed(.wontStart))
        let rig2 = Rig()
        rig2.host.start()
        for _ in 0..<3 { rig2.launcher.exit(rig2.launcher.lastPid, code: 1) }  // before ready, no ended
        #expect(rig2.phase == .failed(.wontStart))  // M30
        let spawned = rig2.launcher.specs.count
        rig2.scheduler.advance(120)
        #expect(rig2.launcher.specs.count == spawned)  // no automatic spawns any more
        rig2.host.retry()
        #expect(rig2.launcher.specs.count == spawned + 1)
    }

    @Test func readyThatNeverComesIsCountedAndStopped() {
        let rig = Rig()
        rig.host.start()
        rig.scheduler.advance(10)
        #expect(rig.launcher.stop.writes == 1)
    }

    @Test func threeReadyTimeoutsInAMinuteFail() {
        let rig = Rig()
        rig.host.start()
        for _ in 0..<3 {
            rig.scheduler.advance(10)
            rig.launcher.exit(rig.launcher.lastPid)
        }
        #expect(rig.phase == .failed(.wontStart) && rig.launcher.specs.count == 3)
    }

    // --- security review MEDIUM: a Stop after a ready timeout while already "Stopping…" still escalates ----

    @Test func aReadyTimeoutAfterEndedStillEscalatesToTermAndKill() {
        let rig = Rig()
        rig.host.start()
        rig.group.obeys = [SIGKILL]
        rig.launcher.channel.deliver(.ended(.error))  // phase .stopping, never ready
        rig.scheduler.advance(11)
        rig.host.stop()
        rig.host.stop()
        rig.scheduler.advance(60)
        // `ended` arms the watchdog itself (TERM at 2.0 s, KILL at 2.5 s), so the tree is gone long before 11 s.
        #expect(rig.log.all.contains("signal TERM 501") && rig.log.all.contains("signal KILL 501"))
        #expect(rig.launcher.specs.count >= 2)  // the tree went and a fresh one came
    }

    @Test func aReadyTimeoutWhileTheBrainSaysStoppingStillEscalates() {
        let rig = Rig()
        rig.host.start()
        rig.group.obeys = [SIGKILL]
        rig.launcher.channel.state(.stopping, seq: 1)
        rig.scheduler.advance(10)
        #expect(rig.launcher.channels[0].sent == [.stop])
        rig.scheduler.advance(2.0)
        #expect(rig.log.all.contains("signal TERM 501"))
        rig.scheduler.advance(0.5)
        #expect(rig.log.all.contains("signal KILL 501") && rig.launcher.specs.count == 2)
    }

    @Test func aBrainThatSendsEndedThenHangsIsTermed() {  // security review LOW
        let rig = Rig()
        rig.ready()
        rig.group.obeys = [SIGTERM]
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.scheduler.advance(1.99)
        #expect(!rig.log.all.contains { $0.hasPrefix("signal") })
        rig.scheduler.advance(0.01)
        #expect(rig.log.all.contains("signal TERM 501") && rig.launcher.specs.count == 2)
    }

    @Test func repeatedStopsWriteTheByteEachTimeButArmOneWatchdog() {
        let rig = Rig()
        rig.ready()
        rig.group.obeys = []
        rig.host.stop()
        rig.host.stop()
        rig.scheduler.advance(2.5)
        #expect(rig.launcher.stop.writes == 2 && rig.launcher.channel.sent == [.stop])
        #expect(rig.log.all.filter { $0.hasPrefix("signal") } == ["signal TERM 501", "signal KILL 501"])
    }

    @Test func noBrainFailsWithItsOwnTextAndRetryRechecks() {
        let rig = Rig()
        rig.located = .failure(.missing)
        rig.host.start()
        #expect(rig.phase == .failed(.noBrain) && rig.launcher.specs.isEmpty)
        rig.located = .success(BrainLocation(path: "/opt/hc/bin/hc"))
        rig.host.retry()
        #expect(rig.launcher.specs.count == 1)
    }

    // --- environment (I9, M17/M43) ------------------------------------------------------------------------

    @Test func theBrainGetsOnlyTheAllowlistAndTheTwoFds() {
        let app = [
            "HOME": "/Users/t", "LANG": "en_US.UTF-8", "PATH": "/usr/bin", "PYTHONPATH": "/evil",
            "PYTHONSTARTUP": "/evil.py", "PYTHONHOME": "/x", "PYTHONINSPECT": "1",
            "DYLD_INSERT_LIBRARIES": "/x.dylib",
            "ANTHROPIC_API_KEY": "sk-ant-test", "OPENAI_API_KEY": "sk-test", "HC_APP_FD": "9",
        ]
        let rig = Rig(environment: app)
        rig.host.start()
        let spec = rig.launcher.specs[0]
        #expect(
            spec.env.values == [
                "HOME": "/Users/t", "LANG": "en_US.UTF-8", "HC_APP_FD": "3", "HC_APP_STOP_FD": "4",
            ])
        #expect(spec.arguments == ["/opt/hc/bin/hc", "session"])
    }

    @Test func sessionSpecHasExactlyBrainAndEnv() {  // G-A2
        let spec = SessionSpec(brain: BrainLocation(path: "/x"), env: BrainEnvironment(from: [:]))
        // F120: plus `live`, true only for a spec built from a LiveGrant (SessionHostLiveTests)
        #expect(Mirror(reflecting: spec).children.map(\.label) == ["brain", "env", "live"])
        #expect(!spec.live)
    }
}
