import Darwin
import Testing

@testable import HCAppCore

/// F120 (contract § 0.3, S3/S4; Rev 1 E4/E5; mutants M5/M6/M13): a grant turns the next spawn into a Live tree,
/// once. Every other way to the next spawn (a Stop, Quit, a crash, the retry, the Live tree's own end) spawns
/// Rehearsal. Nothing persists: a fresh host's first spawn is Rehearsal.
@Suite struct SessionHostLiveTests {
    static let grant = LiveGrant(id: 1)

    static func isLive(_ spec: SessionSpec) -> Bool { spec.env.values["HC_APP_LIVE"] == "1" }

    /// Ready Rehearsal tree → goLive → its group gone → the Live tree spawned.
    func liveTree(_ rig: Rig) {
        rig.ready()
        rig.host.goLive(Self.grant)
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
    }

    @Test func aFreshHostSpawnsRehearsal() {
        let rig = Rig()
        rig.ready()
        #expect(!Self.isLive(rig.launcher.specs[0]) && !rig.launcher.specs[0].live)
        #expect(rig.launcher.specs[0].env.strings.allSatisfy { !$0.hasPrefix("HC_APP_LIVE") })
    }

    @Test func goLiveStopsTheRehearsalTreeAndTheNextSpawnIsLive() {
        let rig = Rig()
        rig.ready()
        rig.log.clear()
        rig.host.goLive(Self.grant)
        #expect(rig.log.all.prefix(2) == ["stop-byte", "channel stop"])
        #expect(rig.snapshot.liveRequested)
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(rig.launcher.specs.count == 2 && Self.isLive(rig.launcher.specs[1]))
        #expect(rig.mode == .live && !rig.snapshot.liveRequested)  // Live-capable tree (ADR 0032)
        rig.launcher.channel.state(.ready, seq: 1, mode: .live)
        #expect(rig.mode == .live && !rig.snapshot.unexpectedLive)
    }

    @Test func theLiveTreesEndSpawnsRehearsal() {
        let rig = Rig()
        liveTree(rig)
        rig.launcher.channel.state(.ready, seq: 1, mode: .live)
        rig.host.stop()  // double-Esc or the Stop button: the tree ends
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(rig.launcher.specs.count == 3 && !Self.isLive(rig.launcher.specs[2]))
        #expect(rig.mode == .rehearsal)
    }

    @Test func aStopWhileTurningOnClearsTheGrant() {
        let rig = Rig()
        rig.ready()
        rig.host.goLive(Self.grant)
        rig.host.stop()
        #expect(!rig.snapshot.liveRequested)
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(rig.launcher.specs.count == 2 && !Self.isLive(rig.launcher.specs[1]))
    }

    @Test func quitWhileTurningOnSpawnsNothing() {
        let rig = Rig()
        rig.ready()
        rig.host.goLive(Self.grant)
        rig.quit()
        rig.launcher.channel.deliver(.ended(.quit))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(rig.launcher.specs.count == 1 && rig.replies == 1)
    }

    @Test func aCrashedLiveTreeAndEveryRetryAreRehearsal() {
        let rig = Rig()
        liveTree(rig)
        rig.launcher.channel.state(.ready, seq: 1, mode: .live)
        rig.launcher.exit(rig.launcher.lastPid, code: 1)  // no `ended`: a crash
        #expect(rig.launcher.specs.count == 3 && !Self.isLive(rig.launcher.specs[2]))
        rig.launcher.exit(rig.launcher.lastPid, code: 1)  // crashes until the guard trips
        rig.launcher.exit(rig.launcher.lastPid, code: 1)
        rig.host.retry()
        #expect(rig.launcher.specs.dropFirst(2).allSatisfy { !Self.isLive($0) })
        #expect(rig.mode == .rehearsal)
    }

    @Test(arguments: ["working", "starting", "live", "stopping"])
    func aGrantIsIgnoredUnlessAReadyRehearsalTree(when: String) {
        let rig = Rig()
        switch when {
        case "working":
            rig.ready()
            rig.launcher.channel.state(.working, seq: 2, app: "Notes")
        case "starting": rig.host.start()
        case "live":
            liveTree(rig)
            rig.launcher.channel.state(.ready, seq: 1, mode: .live)
        default:
            rig.ready()
            rig.host.stop()
        }
        let spawned = rig.launcher.specs.count
        let stops = rig.launcher.stop.writes
        rig.host.goLive(LiveGrant(id: 2))
        #expect(!rig.snapshot.liveRequested && rig.launcher.stop.writes == stops)
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(rig.launcher.specs.dropFirst(spawned).allSatisfy { !Self.isLive($0) })
    }

    @Test func liveRefusedRespawnsRehearsalWithoutACrashAndKeepsTheReason() {
        let rig = Rig()
        liveTree(rig)
        rig.launcher.channel.deliver(
            .state(
                AppChannelCodec.State(
                    seq: 1, phase: .starting, mode: .rehearsal, agentID: "agt_cli", agentName: "cli",
                    app: nil,
                    liveBlock: .notTrusted)))
        #expect(rig.snapshot.liveBlock == nil)  // a Live tree's block is never the switch's disabled reason
        rig.launcher.channel.deliver(.ended(.liveRefused))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(rig.launcher.specs.count == 3 && !Self.isLive(rig.launcher.specs[2]))
        #expect(rig.snapshot.liveRefused == .notTrusted)
        for round in 0..<4 {  // never counted as crashes
            rig.launcher.channel.state(.ready, seq: 1)
            rig.host.goLive(LiveGrant(id: 10 + round))
            rig.launcher.channel.deliver(.ended(.stopped))
            rig.launcher.exit(rig.launcher.lastPid)
            #expect(Self.isLive(rig.launcher.specs.last!))
            rig.launcher.channel.deliver(.ended(.liveRefused))
            rig.launcher.exit(rig.launcher.lastPid)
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
