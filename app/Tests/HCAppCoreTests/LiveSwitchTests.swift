import Testing

@testable import HCAppCore

/// F120 (contract § 0.3, S1/S2; mutants M3/M4): the click-source rule and the switch model. Pure: the facts are
/// what the switch view reads off each real event (fields 41, 45, 42 and 7); nothing here posts anything.
@Suite struct LiveClickTests {
    static let human = LiveClick.Facts(sourcePid: 0, stateID: 1, userData: 0, subtype: 0)

    static func press(
        _ control: LiveClick.Control = .toggle, inside: Bool = true, facts: LiveClick.Facts? = human,
        clicks: Int = 1
    ) -> LiveClick.Press {
        LiveClick.Press(control: control, inside: inside, facts: facts, clickCount: clicks)
    }

    @Test func aHumanClickOnTheSwitchWhileReadyCounts() {
        #expect(LiveClick.decide(down: Self.press(), up: Self.press(), phase: .ready) == .toggle)
    }

    @Test(arguments: [
        LiveClick.Facts(sourcePid: 4242, stateID: 1, userData: 0, subtype: 0),  // a posted event's pid
        LiveClick.Facts(sourcePid: 0, stateID: 0, userData: 0, subtype: 0),  // combined session state
        LiveClick.Facts(sourcePid: 0, stateID: 7, userData: 0, subtype: 0),  // a private source
        LiveClick.Facts(sourcePid: 0, stateID: 1, userData: 99, subtype: 0),  // tagged user data
        LiveClick.Facts(sourcePid: 0, stateID: 1, userData: 0, subtype: 1),  // tablet point
        LiveClick.Facts(sourcePid: 0, stateID: 1, userData: 0, subtype: 2),  // tablet proximity
        LiveClick.Facts(sourcePid: 4242, stateID: 1, userData: 0, subtype: 3),  // a posted "trackpad" click
    ])
    func anyNonHumanFactOnTheUpIsRefused(facts: LiveClick.Facts) {
        #expect(LiveClick.decide(down: Self.press(), up: Self.press(facts: facts), phase: .ready) == nil)
        #expect(LiveClick.decide(down: Self.press(facts: facts), up: Self.press(), phase: .ready) == nil)
    }

    /// music-fixes: a built-in trackpad's click carries the touch subtype (3); it is a real click.
    @Test func aTrackpadClickCounts() {
        let trackpad = LiveClick.Facts(sourcePid: 0, stateID: 1, userData: 0, subtype: 3)
        let press = Self.press(facts: trackpad)
        #expect(LiveClick.decide(down: press, up: press, phase: .ready) == .toggle)
    }

    @Test func aMissingEventOrDownIsRefused() {
        #expect(LiveClick.decide(down: Self.press(facts: nil), up: Self.press(), phase: .ready) == nil)
        #expect(LiveClick.decide(down: nil, up: Self.press(), phase: .ready) == nil)
    }

    @Test func doubleClicksAndUpsOutsideAreRefused() {
        #expect(
            LiveClick.decide(down: Self.press(clicks: 2), up: Self.press(clicks: 2), phase: .ready) == nil)
        #expect(LiveClick.decide(down: Self.press(), up: Self.press(inside: false), phase: .ready) == nil)
    }

    @Test(arguments: [
        SessionHost.Phase.working(app: "Notes"), .starting, .stopping, .quitting, .otherSession,
        .failed(.wontStart),
    ])
    func onlyAReadyTreeCanBeTurnedOn(phase: SessionHost.Phase) {
        #expect(LiveClick.decide(down: Self.press(), up: Self.press(), phase: phase) == nil)
    }
}

/// ADR 0063 (human 2026-12-22): the app starts in Live. The model's launch grant is asked for once, with no
/// click and no explanation; afterwards the switch toggles: a press while Live is the switch to Rehearsal (no
/// click rule: lowering), a press in Rehearsal asks for Live (only a real click, only while ready).
@Suite struct LiveSwitchModelTests {
    static func snap(
        _ phase: SessionHost.Phase = .ready, mode: Mode = .rehearsal, block: AppChannelCodec.LiveBlock? = nil,
        refused: AppChannelCodec.LiveBlock? = nil, requested: Bool = false
    ) -> SessionHost.Snapshot {
        var snapshot = SessionHost.Snapshot(phase: phase, mode: mode, agentName: "cli", unexpectedLive: false)
        snapshot.liveBlock = block
        snapshot.liveRefused = refused
        snapshot.liveRequested = requested
        return snapshot
    }

    static func click(_ model: LiveSwitchModel, human: Bool = true) -> [LiveSwitchModel.Effect] {
        let facts =
            human ? LiveClickTests.human : LiveClick.Facts(sourcePid: 77, stateID: 1, userData: 0, subtype: 0)
        let press = LiveClickTests.press(facts: facts)
        return model.click(down: press, up: press)
    }

    static func isGoLive(_ effects: [LiveSwitchModel.Effect]) -> Bool {
        guard effects.count == 1, case .goLive = effects[0] else { return false }
        return true
    }

    @Test func theLaunchAsksForLiveOnceWithoutAClick() {
        let model = LiveSwitchModel()
        #expect(Self.isGoLive(model.launch()))
        #expect(model.state == .turningOn)
        #expect(model.launch().isEmpty)  // once per launch
    }

    @Test func oneHumanClickInRehearsalAsksForLiveWithNoExplanation() {
        let model = LiveSwitchModel()
        model.snapshot(Self.snap())
        #expect(model.state == .rehearsal && model.enabled)
        #expect(Self.isGoLive(Self.click(model)))
        #expect(model.state == .turningOn)
        #expect(Self.click(model).isEmpty)  // no second request
    }

    @Test func aClickThatFailsTheRuleChangesNothing() {
        let model = LiveSwitchModel()
        model.snapshot(Self.snap())
        #expect(Self.click(model, human: false).isEmpty && model.state == .rehearsal)
    }

    @Test func aBlockedTreeIsUnavailableWithItsReason() {
        let model = LiveSwitchModel()
        model.snapshot(Self.snap(block: .stopGesture))
        #expect(model.state == .unavailable(.stopGesture) && !model.enabled)
        #expect(Self.click(model).isEmpty)
        model.snapshot(Self.snap())
        #expect(model.state == .rehearsal && model.enabled)
    }

    @Test func aRefusedLaunchIsANoteUnderAnEnabledSwitch() {
        let model = LiveSwitchModel()
        _ = model.launch()
        model.snapshot(Self.snap(refused: .notTrusted))
        #expect(model.state == .rehearsal && model.enabled && model.note == .notTrusted)
        #expect(model.noteLine == AppText.liveRefusedNote(.notTrusted))
    }

    @Test func liveFollowsTheSnapshotAndAClickWhileLiveIsTheSwitchToRehearsal() {
        let model = LiveSwitchModel()
        model.snapshot(Self.snap(.working(app: "Notes"), mode: .live))
        #expect(model.state == .live && model.statusLine == AppText.liveOnLine)
        let off = LiveClickTests.press(facts: nil)  // lowering needs no click rule
        #expect(model.click(down: off, up: off) == [.rehearsal])
        model.snapshot(Self.snap())  // the tree ended; a fresh Rehearsal tree
        #expect(model.state == .rehearsal && model.statusLine == AppText.liveOffLine)
    }

    @Test func aRequestedGrantShowsTurningOn() {
        let model = LiveSwitchModel()
        model.snapshot(Self.snap(.stopping, requested: true))
        #expect(model.state == .turningOn)
    }

    @Test func notReadyIsShownButNotEnabled() {
        let model = LiveSwitchModel()
        model.snapshot(Self.snap(.working(app: "Notes")))
        #expect(model.state == .rehearsal && !model.enabled)
        #expect(Self.click(model).isEmpty)
    }
}

/// ADR 0063: the menu names the switch by where it goes, and a refused Live says so in one line.
@Suite struct LiveMenuTests {
    @Test func theMenuItemNamesTheOtherMode() {
        let live = MenuModel(LiveSwitchModelTests.snap(mode: .live), build: "x")
        #expect(live.items.contains { $0.title == AppText.liveMenuToRehearsal && $0.action == .openLive })
        #expect(live.items[1].title == AppText.liveLine && AppText.liveLine == "Live — acts in your apps")
        let rehearsal = MenuModel(LiveSwitchModelTests.snap(), build: "x")
        #expect(rehearsal.items.contains { $0.title == AppText.liveMenuToLive && $0.action == .openLive })
    }

    @Test(arguments: [AppChannelCodec.LiveBlock.stopGesture, .notTrusted, .unavailable])
    func aRefusedLiveIsALineInTheMenu(block: AppChannelCodec.LiveBlock) {
        // The tap still blocked (no secure typing): not a pause (ADR 0063 amendment, LivePauseTests).
        let model = MenuModel(LiveSwitchModelTests.snap(block: .stopGesture, refused: block), build: "x")
        #expect(model.items.contains { $0.title == AppText.liveRefusedMenu(block) && !$0.enabled })
        let fine = MenuModel(LiveSwitchModelTests.snap(), build: "x")
        #expect(!fine.items.contains { $0.title == AppText.liveRefusedMenu(block) })
    }
}
