import Testing

@testable import HCAppCore

/// ADR 0063 amendment (human 2026-12-22): a Live refused for a passing reason (secure typing in another app, the
/// stop tap briefly unhealthy, Live unavailable) is a pause. Live comes back by itself through the switch model's
/// own grant once the cause is gone, and on a task sent while still paused; the menu and the task say why. Never
/// after the user chose Rehearsal, never for Accessibility missing, and the brain still decides whether Live arms.
@Suite struct LivePauseTests {
    static func snap(
        _ phase: SessionHost.Phase = .ready, mode: Mode = .rehearsal, block: AppChannelCodec.LiveBlock? = nil,
        refused: AppChannelCodec.LiveBlock? = .stopGesture, requested: Bool = false, chosen: Bool = false,
        secure: Bool = false
    ) -> SessionHost.Snapshot {
        var snapshot = LiveSwitchModelTests.snap(
            phase, mode: mode, block: block, refused: refused, requested: requested)
        snapshot.rehearsalChosen = chosen
        snapshot.secureTyping = secure
        return snapshot
    }

    static func isGoLive(_ effects: [LiveSwitchModel.Effect]) -> Bool {
        LiveSwitchModelTests.isGoLive(effects)
    }

    // --- what counts as a pause ----------------------------------------------------------------------------

    @Test func secureTypingIsAPauseWhateverThePhase() {
        for phase in [SessionHost.Phase.ready, .starting, .working(app: "Notes")] {
            #expect(Self.snap(phase, block: .stopGesture, secure: true).livePause == .secureTyping)
        }
        #expect(Self.snap(refused: .unavailable, secure: true).livePause == .secureTyping)
    }

    @Test func aReadyTreeWithNothingInTheWayIsResumable() {
        #expect(Self.snap().livePause == .resumable)
        #expect(Self.snap(refused: .unavailable).livePause == .resumable)
    }

    @Test func aTapStillBlockedWithoutSecureTypingIsNotAPause() {
        // Input Monitoring missing, or macOS turned the watch off: the old "Live needs Input Monitoring" line.
        #expect(Self.snap(block: .stopGesture).livePause == nil)
    }

    @Test func neverAPause() {
        #expect(Self.snap(refused: nil, secure: true).livePause == nil)  // nothing was refused
        #expect(Self.snap(refused: .notTrusted, secure: true).livePause == nil)  // Accessibility: not passing
        #expect(Self.snap(chosen: true, secure: true).livePause == nil)  // the user chose Rehearsal
        #expect(Self.snap(chosen: true).livePause == nil)
        #expect(Self.snap(mode: .live).livePause == nil)
        #expect(Self.snap(requested: true).livePause == nil)  // already asking again
        #expect(Self.snap(.starting).livePause == nil)  // not resumable before the tree is ready
        #expect(Self.snap(.working(app: "Notes")).livePause == nil)
    }

    // --- the switch model asks again --------------------------------------------------------------------

    @Test func theSwitchAsksAgainOnceTheCauseIsGone() {
        let model = LiveSwitchModel()
        _ = model.launch()
        model.snapshot(Self.snap(block: .stopGesture, secure: true))
        #expect(model.autoResume().isEmpty)
        #expect(model.noteLine == AppText.livePausedSecureNote)
        model.snapshot(Self.snap())
        #expect(Self.isGoLive(model.autoResume()))
        #expect(model.state == .turningOn && model.autoResume().isEmpty)  // one ask per snapshot
    }

    @Test func automaticAsksAreBoundedUntilLiveIsOn() {
        let model = LiveSwitchModel()
        for _ in 0..<LiveSwitchModel.autoResumeLimit {
            model.snapshot(Self.snap())
            #expect(Self.isGoLive(model.autoResume()))
        }
        model.snapshot(Self.snap())
        #expect(model.autoResume().isEmpty)  // a refusal that keeps coming back stops here
        #expect(Self.isGoLive(model.resumeForTask()))  // a task the user sends still asks
        var live = Self.snap(mode: .live, refused: nil)
        live.liveConfirmed = true  // the brain reported Live (armed)
        model.snapshot(live)
        model.snapshot(Self.snap())
        #expect(Self.isGoLive(model.autoResume()))  // Live came on in between: the count starts over
    }

    @Test func noAskWithoutAResumablePause() {
        for snapshot in [
            Self.snap(chosen: true), Self.snap(refused: .notTrusted), Self.snap(secure: true),
            Self.snap(block: .stopGesture), Self.snap(.working(app: "Notes")), Self.snap(refused: nil),
        ] {
            let model = LiveSwitchModel()
            model.snapshot(snapshot)
            #expect(model.autoResume().isEmpty && model.resumeForTask().isEmpty)
        }
    }

    // --- through the host: the launch's refusal, the pause, the resume -------------------------------------

    static func refusedLaunch(_ rig: Rig, _ model: LiveSwitchModel) {
        for effect in model.launch() {
            if case .goLive(let grant) = effect { rig.host.goLive(grant) }
        }
        rig.host.start()
        rig.launcher.channel.deliver(  // the refused Live tree's block, then its end
            .state(
                AppChannelCodec.State(
                    seq: 1, phase: .starting, mode: .rehearsal, agentID: "agt_cli", agentName: "cli",
                    app: nil,
                    liveBlock: .stopGesture)))
        rig.launcher.channel.deliver(.ended(.liveRefused))
        rig.launcher.exit(rig.launcher.lastPid)
    }

    static func rehearsalState(_ rig: Rig, seq: Int64, block: AppChannelCodec.LiveBlock?) {
        rig.launcher.channel.deliver(
            .state(
                AppChannelCodec.State(
                    seq: seq, phase: .ready, mode: .rehearsal, agentID: "agt_cli", agentName: "cli", app: nil,
                    liveBlock: block)))
    }

    @Test func aLaunchRefusedForSecureTypingComesBackLiveWhenItIsOff() {
        let rig = Rig()
        let model = LiveSwitchModel()
        rig.secureTyping = true
        Self.refusedLaunch(rig, model)
        #expect(rig.launcher.specs.count == 2 && !SessionHostLiveTests.isLive(rig.launcher.specs[1]))
        #expect(rig.snapshot.liveRefused == .stopGesture)
        Self.rehearsalState(rig, seq: 1, block: .stopGesture)
        #expect(rig.snapshot.livePause == .secureTyping)
        model.snapshot(rig.snapshot)
        #expect(model.autoResume().isEmpty)
        let menu = MenuModel(rig.snapshot, build: "x")
        #expect(menu.items.contains { $0.title == AppText.livePausedSecureMenu })
        #expect(!menu.items.contains { $0.title == AppText.liveRefusedMenu(.stopGesture) })
        rig.secureTyping = false  // the client's tap is ok again; the brain re-reports its state
        Self.rehearsalState(rig, seq: 2, block: nil)
        #expect(rig.snapshot.livePause == .resumable)
        model.snapshot(rig.snapshot)
        for effect in model.autoResume() {
            if case .goLive(let grant) = effect { rig.host.goLive(grant) }
        }
        #expect(rig.snapshot.liveRefused == nil)  // the grant clears the refusal
        #expect(rig.snapshot.liveRequested && rig.snapshot.livePause == nil)
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(rig.launcher.specs.count == 3 && SessionHostLiveTests.isLive(rig.launcher.specs[2]))
    }

    /// Security review HIGH: a Live-capable tree shows `mode: live` from its spawn, before its arm is decided;
    /// only a confirmed Live report may reset the count, or `unavailable` refusals respawn trees forever.
    @Test func repeatedRefusalsStopAfterTheLimitWithEverySnapshotSeen() {
        let rig = Rig()
        let model = LiveSwitchModel()
        var pending: [LiveSwitchModel.Effect] = []
        let snapshots = { rig.snapshots.count }
        var seen = 0
        func feed() {  // every published snapshot reaches the model, as in the app
            while seen < snapshots() {
                model.snapshot(rig.snapshots[seen])
                seen += 1
            }
        }
        Self.refusedLaunch(rig, model)
        for _ in 0..<10 {
            rig.launcher.channel.state(.ready, seq: 1)  // a Rehearsal tree, tap ok
            feed()
            pending = model.autoResume()
            guard case .goLive(let grant)? = pending.first else { break }
            rig.host.goLive(grant)
            feed()
            rig.launcher.channel.deliver(.ended(.stopped))
            rig.launcher.exit(rig.launcher.lastPid)  // the Live-capable tree spawns
            rig.launcher.channel.state(.starting, seq: 1, mode: .rehearsal)
            feed()
            rig.launcher.channel.deliver(.ended(.liveRefused))  // `unavailable` (no block reported)
            rig.launcher.exit(rig.launcher.lastPid)
            feed()
        }
        let live = rig.launcher.specs.filter { SessionHostLiveTests.isLive($0) }.count
        #expect(live == 1 + LiveSwitchModel.autoResumeLimit)  // the launch's, then at most the limit
    }

    @Test func aConfirmedLiveResetsTheCount() {
        let model = LiveSwitchModel()
        for _ in 0..<LiveSwitchModel.autoResumeLimit {
            model.snapshot(Self.snap())
            _ = model.autoResume()
        }
        var spawnedLive = Self.snap(.starting, mode: .live, refused: nil)
        model.snapshot(spawnedLive)  // Live-capable, not armed yet: no reset
        model.snapshot(Self.snap())
        #expect(model.autoResume().isEmpty)
        spawnedLive.liveConfirmed = true
        model.snapshot(spawnedLive)
        model.snapshot(Self.snap())
        #expect(Self.isGoLive(model.autoResume()))
    }

    @Test func theUsersRehearsalIsKept() {
        let rig = Rig()
        rig.host.goLive(SessionHostLiveTests.grant)
        rig.host.start()
        rig.host.goRehearsal()  // chosen while the Live tree was still arming, which then refused
        rig.launcher.channel.deliver(.ended(.liveRefused))
        rig.launcher.exit(rig.launcher.lastPid)
        Self.rehearsalState(rig, seq: 1, block: nil)
        #expect(rig.snapshot.rehearsalChosen && rig.snapshot.livePause == nil)
        let model = LiveSwitchModel()
        model.snapshot(rig.snapshot)
        #expect(model.autoResume().isEmpty && model.resumeForTask().isEmpty)
        rig.host.goLive(LiveGrant(id: 9))  // the user's switch to Live clears the choice
        #expect(!rig.snapshot.rehearsalChosen)
    }

    // --- the menu ------------------------------------------------------------------------------------------

    @Test func theMenuTellsAPauseFromAMissingGrant() {
        let secure = MenuModel(Self.snap(block: .stopGesture, secure: true), build: "x")
        #expect(secure.items.contains { $0.title == AppText.livePausedSecureMenu && !$0.enabled })
        let missing = MenuModel(Self.snap(block: .stopGesture), build: "x")
        #expect(missing.items.contains { $0.title == AppText.liveRefusedMenu(.stopGesture) })
        #expect(!missing.items.contains { $0.title == AppText.livePausedSecureMenu })
        let resumable = MenuModel(Self.snap(), build: "x")
        #expect(resumable.items.contains { $0.title == AppText.livePausedResumableMenu })
        #expect(AppText.livePausedSecureMenu.contains("secure typing"))
    }

    // --- a task sent while paused ---------------------------------------------------------------------------

    @Test func aTaskWhileSecureTypingIsOnSaysSoAndSendsNothing() {
        let rig = BarRig()
        rig.model.snapshot(Self.snap(block: .stopGesture, secure: true))
        rig.open()
        var resumed = 0
        rig.driver.resumeLive = { resumed += 1 }
        rig.type("open Google Chrome")
        #expect(rig.host.sent.isEmpty && resumed == 0)
        #expect(rig.model.notice == AppText.livePausedTask && rig.model.pauseNotice == AppText.livePausedTask)
        #expect(rig.model.field == "open Google Chrome")  // kept for a resend
    }

    @Test func aTaskOnceTheCauseIsGoneAsksForLiveAndIsNotKept() {
        let rig = BarRig()
        rig.model.snapshot(Self.snap())
        rig.open()
        var resumed = 0
        rig.driver.resumeLive = { resumed += 1 }
        rig.type("open Google Chrome")
        #expect(rig.host.sent.isEmpty && resumed == 1 && rig.model.pending == nil)
        #expect(rig.model.notice == AppText.liveResumingTask)
        rig.model.snapshot(BarRig.snap(.ready, mode: .live))  // Live is on: the next task goes out
        rig.type("open Google Chrome")
        #expect(rig.host.sent.count == 1 && resumed == 1 && rig.model.pauseNotice == nil)
    }

    @Test func aTaskWithoutAPauseIsUnchanged() {
        let rig = BarRig()
        rig.model.snapshot(Self.snap(block: .stopGesture))  // Input Monitoring missing: Rehearsal as before
        rig.open()
        rig.type("add bread")
        #expect(rig.host.sent.count == 1 && rig.model.pauseNotice == nil)
    }

    @Test func aSpokenTaskWhilePausedSaysSoInTheCaption() {
        let flow = PTTWiringFlowTests.Flow()
        flow.bar.snapshot(Self.snap(block: .stopGesture, secure: true))
        flow.driver.perform(flow.ptt.press(captured: flow.workspace.frontmost()))
        let utt = PTTWiringFlowTests.utt
        flow.rig.launcher.channel.deliver(.mic(.init(id: utt, state: .listening, reason: nil)))
        flow.pressAgain()
        flow.rig.launcher.channel.deliver(.heard(.init(id: utt, final: true, text: "open Google Chrome")))
        #expect(!flow.sent.contains { if case .task = $0 { true } else { false } })
        #expect(flow.bar.voiceHint?.text == AppText.livePausedTask)
    }
}
