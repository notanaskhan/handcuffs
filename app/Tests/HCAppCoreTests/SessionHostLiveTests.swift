import Darwin
import Testing

@testable import HCAppCore

/// F120, changed by ADR 0063 (human 2026-12-22): the app starts in Live. The switch model's launch grant (given
/// to `goLive` before the first spawn) is the session's standing Live grant: every later spawn (after a Stop, a
/// crash, the retry, a back-off) is Live too. Only the user's switch to Rehearsal (`goRehearsal`), a
/// `live_refused` tree (stop gesture or Accessibility missing) or Quit drops it. Nothing persists: a fresh host
/// without a grant spawns Rehearsal, and a fresh launch grants again.
@Suite struct SessionHostLiveTests {
    static let grant = LiveGrant(id: 1)

    static func isLive(_ spec: SessionSpec) -> Bool { spec.env.values["HC_APP_LIVE"] == "1" }

    /// The app's launch: the grant before the first spawn, then a ready Live tree.
    func liveTree(_ rig: Rig) {
        rig.host.goLive(Self.grant)
        rig.ready()
        rig.launcher.channel.state(.ready, seq: 2, mode: .live)
    }

    /// Ends the current tree (as after a Stop) and lets the host respawn.
    func endTree(_ rig: Rig, _ reason: AppChannelCodec.EndReason = .stopped) {
        rig.launcher.channel.deliver(.ended(reason))
        rig.launcher.exit(rig.launcher.lastPid)
    }

    @Test func aGrantBeforeTheFirstSpawnMakesTheFirstTreeLive() {
        let rig = Rig()
        rig.host.goLive(Self.grant)
        #expect(rig.launcher.specs.isEmpty && rig.launcher.stops.isEmpty)  // nothing to stop yet
        rig.ready()
        #expect(
            rig.launcher.specs.count == 1 && Self.isLive(rig.launcher.specs[0]) && rig.launcher.specs[0].live)
        #expect(rig.mode == .live && !rig.snapshot.unexpectedLive)
    }

    @Test func aFreshHostWithoutAGrantSpawnsRehearsal() {
        let rig = Rig()
        rig.ready()
        #expect(!Self.isLive(rig.launcher.specs[0]) && !rig.launcher.specs[0].live)
        #expect(rig.launcher.specs[0].env.strings.allSatisfy { !$0.hasPrefix("HC_APP_LIVE") })
    }

    @Test func goLiveStopsAReadyRehearsalTreeAndTheNextSpawnIsLive() {
        let rig = Rig()
        rig.ready()
        rig.log.clear()
        rig.host.goLive(Self.grant)
        #expect(rig.log.all.prefix(2) == ["stop-byte", "channel stop"])
        #expect(rig.snapshot.liveRequested)
        endTree(rig)
        #expect(rig.launcher.specs.count == 2 && Self.isLive(rig.launcher.specs[1]))
        #expect(rig.mode == .live)
        rig.launcher.channel.state(.ready, seq: 1, mode: .live)
        #expect(rig.mode == .live && !rig.snapshot.unexpectedLive)
    }

    @Test func aStopEndsTheLiveTreeAtOnceAndTheNextTreeIsLiveAgain() {
        let rig = Rig()
        liveTree(rig)
        rig.log.clear()
        rig.host.stop()  // double-Esc or the Stop button
        #expect(rig.log.all.prefix(2) == ["stop-byte", "channel stop"])
        endTree(rig)
        #expect(rig.launcher.specs.count == 2 && Self.isLive(rig.launcher.specs[1]))
    }

    @Test func aCrashedLiveTreeAndTheRetryComeBackLive() {
        let rig = Rig()
        liveTree(rig)
        rig.launcher.exit(rig.launcher.lastPid, code: 1)  // no `ended`: a crash
        #expect(rig.launcher.specs.count == 2 && Self.isLive(rig.launcher.specs[1]))
        rig.launcher.exit(rig.launcher.lastPid, code: 1)  // crashes until the guard trips
        rig.launcher.exit(rig.launcher.lastPid, code: 1)
        #expect(rig.phase == .failed(.wontStart))
        rig.host.retry()
        #expect(rig.launcher.specs.allSatisfy { Self.isLive($0) })
    }

    @Test func goRehearsalStopsTheLiveTreeAndEveryLaterSpawnIsRehearsal() {
        let rig = Rig()
        liveTree(rig)
        rig.log.clear()
        rig.host.goRehearsal()
        #expect(rig.log.all.prefix(2) == ["stop-byte", "channel stop"])
        #expect(!rig.snapshot.liveRequested)
        endTree(rig)
        #expect(rig.launcher.specs.count == 2 && !Self.isLive(rig.launcher.specs[1]))
        rig.launcher.channel.state(.ready, seq: 1)
        rig.host.stop()
        endTree(rig)
        #expect(rig.launcher.specs.count == 3 && !Self.isLive(rig.launcher.specs[2]))
        #expect(rig.mode == .rehearsal)
    }

    @Test func goRehearsalOnARehearsalTreeStopsNothing() {
        let rig = Rig()
        rig.ready()
        let stops = rig.launcher.stop.writes
        rig.host.goRehearsal()
        #expect(rig.launcher.stop.writes == stops && rig.launcher.specs.count == 1)
    }

    @Test func quitSpawnsNothing() {
        let rig = Rig()
        liveTree(rig)
        rig.quit()
        endTree(rig, .quit)
        #expect(rig.launcher.specs.count == 1 && rig.replies == 1)
    }

    @Test(arguments: ["working", "starting", "stopping"])
    func aGrantIsIgnoredWhileARehearsalTreeIsNotReady(when: String) {
        let rig = Rig()
        switch when {
        case "working":
            rig.ready()
            rig.launcher.channel.state(.working, seq: 2, app: "Notes")
        case "starting": rig.host.start()
        default:
            rig.ready()
            rig.host.stop()
        }
        let spawned = rig.launcher.specs.count
        let stops = rig.launcher.stop.writes
        rig.host.goLive(LiveGrant(id: 2))
        #expect(!rig.snapshot.liveRequested && rig.launcher.stop.writes == stops)
        endTree(rig)
        #expect(rig.launcher.specs.dropFirst(spawned).allSatisfy { !Self.isLive($0) })
    }

    @Test func aSecondGrantOnALiveTreeStopsNothing() {
        let rig = Rig()
        liveTree(rig)
        let stops = rig.launcher.stop.writes
        rig.host.goLive(LiveGrant(id: 2))
        #expect(rig.launcher.stop.writes == stops && rig.launcher.specs.count == 1)
    }

    @Test func liveRefusedFallsBackToRehearsalWithoutACrashAndKeepsTheReason() {
        let rig = Rig()
        rig.host.goLive(Self.grant)
        rig.host.start()
        rig.launcher.channel.deliver(
            .state(
                AppChannelCodec.State(
                    seq: 1, phase: .starting, mode: .rehearsal, agentID: "agt_cli", agentName: "cli",
                    app: nil,
                    liveBlock: .stopGesture)))
        #expect(rig.snapshot.liveBlock == nil)  // a Live tree's block is never the switch's disabled reason
        endTree(rig, .liveRefused)
        #expect(rig.launcher.specs.count == 2 && !Self.isLive(rig.launcher.specs[1]))
        #expect(rig.snapshot.liveRefused == .stopGesture && !rig.snapshot.liveRequested)
        rig.launcher.channel.state(.ready, seq: 1)
        rig.host.stop()  // the fallback is the session's mode: a Stop doesn't bring Live back
        endTree(rig)
        #expect(!Self.isLive(rig.launcher.specs.last!))
        for round in 0..<4 {  // the user's switch tries again; refusals are never counted as crashes
            rig.launcher.channel.state(.ready, seq: 1)
            rig.host.goLive(LiveGrant(id: 10 + round))
            endTree(rig)
            #expect(Self.isLive(rig.launcher.specs.last!))
            endTree(rig, .liveRefused)
            #expect(!Self.isLive(rig.launcher.specs.last!))
        }
        #expect(rig.phase != .failed(.wontStart))
    }

    @Test func aRehearsalTreesBlockIsTheSnapshots() {
        let rig = Rig()
        rig.host.start()
        rig.launcher.channel.deliver(
            .state(
                AppChannelCodec.State(
                    seq: 1, phase: .ready, mode: .rehearsal, agentID: "agt_cli", agentName: "cli", app: nil,
                    liveBlock: .stopGesture)))
        #expect(rig.snapshot.liveBlock == .stopGesture)
        rig.launcher.channel.state(.ready, seq: 2)
        #expect(rig.snapshot.liveBlock == nil)
    }

    @Test func aSpecWithoutAGrantIsNeverLive() {
        let spec = SessionSpec(
            brain: BrainLocation(path: "/x/hc"), env: BrainEnvironment(from: ["HC_APP_LIVE": "1"]))
        #expect(!spec.live && spec.env.values["HC_APP_LIVE"] == nil)
        #expect(!TreeFacts(spec: spec).liveCapable)
    }
}
