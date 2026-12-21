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
        #expect(
            LiveClick.decide(down: Self.press(.turnOn), up: Self.press(.turnOn), phase: .ready) == .turnOn)
    }

    @Test(arguments: [
        LiveClick.Facts(sourcePid: 4242, stateID: 1, userData: 0, subtype: 0),  // a posted event's pid
        LiveClick.Facts(sourcePid: 0, stateID: 0, userData: 0, subtype: 0),  // combined session state
        LiveClick.Facts(sourcePid: 0, stateID: 7, userData: 0, subtype: 0),  // a private source
        LiveClick.Facts(sourcePid: 0, stateID: 1, userData: 99, subtype: 0),  // tagged user data
        LiveClick.Facts(sourcePid: 0, stateID: 1, userData: 0, subtype: 1),  // tablet point
    ])
    func anyNonHumanFactOnTheUpIsRefused(facts: LiveClick.Facts) {
        #expect(LiveClick.decide(down: Self.press(), up: Self.press(facts: facts), phase: .ready) == nil)
        #expect(LiveClick.decide(down: Self.press(facts: facts), up: Self.press(), phase: .ready) == nil)
    }

    @Test func aMissingEventOrDownIsRefused() {
        #expect(LiveClick.decide(down: Self.press(facts: nil), up: Self.press(), phase: .ready) == nil)
        #expect(LiveClick.decide(down: nil, up: Self.press(), phase: .ready) == nil)
    }

    @Test func doubleClicksUpsOutsideAndOtherControlsAreRefused() {
        #expect(LiveClick.decide(down: Self.press(clicks: 2), up: Self.press(clicks: 2), phase: .ready) == nil)
        #expect(LiveClick.decide(down: Self.press(), up: Self.press(inside: false), phase: .ready) == nil)
        #expect(LiveClick.decide(down: Self.press(.turnOn), up: Self.press(), phase: .ready) == nil)
    }

    @Test(arguments: [
        SessionHost.Phase.working(app: "Notes"), .starting, .stopping, .quitting, .otherSession,
        .failed(.wontStart),
    ])
    func onlyAReadyTreeCanBeTurnedOn(phase: SessionHost.Phase) {
        #expect(LiveClick.decide(down: Self.press(), up: Self.press(), phase: phase) == nil)
    }
}

final class FakeExplanation: LiveExplanationStore {
    var explanationSeen = false
    var writes = 0
    init(seen: Bool = false) { explanationSeen = seen }
    func markSeen() {
        explanationSeen = true
        writes += 1
    }
}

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

    static func click(_ model: LiveSwitchModel, _ control: LiveClick.Control = .toggle, human: Bool = true)
        -> [LiveSwitchModel.Effect]
    {
        let facts = human ? LiveClickTests.human : LiveClick.Facts(sourcePid: 77, stateID: 1, userData: 0, subtype: 0)
        let press = LiveClickTests.press(control, facts: facts)
        return model.click(down: press, up: press)
    }

    @Test func theFirstClickExplainsAndCancelKeepsRehearsalWithNothingStored() {
        let store = FakeExplanation()
        let model = LiveSwitchModel(store: store)
        model.snapshot(Self.snap())
        #expect(model.state == .rehearsal && model.enabled)
        #expect(Self.click(model).isEmpty)
        #expect(model.state == .explaining)
        model.cancel()
        #expect(model.state == .rehearsal && store.writes == 0 && !store.explanationSeen)
    }

    @Test func turnOnLiveStoresSeenAndAsksForLiveOnce() {
        let store = FakeExplanation()
        let model = LiveSwitchModel(store: store)
        model.snapshot(Self.snap())
        _ = Self.click(model)
        let effects = Self.click(model, .turnOn)
        guard case .goLive = effects.first, effects.count == 1 else {
            Issue.record("expected one goLive, got \(effects)")
            return
        }
        #expect(store.explanationSeen && store.writes == 1)
        #expect(model.state == .turningOn)
        #expect(Self.click(model).isEmpty && Self.click(model, .turnOn).isEmpty)  // no second request
    }

    @Test func onceSeenOneClickAsksForLive() {
        let model = LiveSwitchModel(store: FakeExplanation(seen: true))
        model.snapshot(Self.snap())
        guard case .goLive = Self.click(model).first else {
            Issue.record("expected goLive")
            return
        }
        #expect(model.state == .turningOn)
    }

    @Test func aClickThatFailsTheRuleChangesNothing() {
        let model = LiveSwitchModel(store: FakeExplanation(seen: true))
        model.snapshot(Self.snap())
        #expect(Self.click(model, human: false).isEmpty && model.state == .rehearsal)
        let explaining = LiveSwitchModel(store: FakeExplanation())
        explaining.snapshot(Self.snap())
        #expect(Self.click(explaining, human: false).isEmpty && explaining.state == .rehearsal)
        _ = Self.click(explaining)
        #expect(Self.click(explaining, .turnOn, human: false).isEmpty && explaining.state == .explaining)
    }

    @Test func turnOnIsOnlyForTheExplanationAndTheToggleNeverSkipsIt() {
        let model = LiveSwitchModel(store: FakeExplanation())
        model.snapshot(Self.snap())
        #expect(Self.click(model, .turnOn).isEmpty && model.state == .rehearsal)
    }

    @Test func aBlockedTreeIsUnavailableWithItsReason() {
        let model = LiveSwitchModel(store: FakeExplanation(seen: true))
        model.snapshot(Self.snap(block: .stopGesture))
        #expect(model.state == .unavailable(.stopGesture) && !model.enabled)
        #expect(Self.click(model).isEmpty)
        model.snapshot(Self.snap())
        #expect(model.state == .rehearsal && model.enabled)
    }

    @Test func aRefusedAttemptIsANoteUnderAnEnabledSwitch() {
        let model = LiveSwitchModel(store: FakeExplanation(seen: true))
        model.snapshot(Self.snap(refused: .notTrusted))
        #expect(model.state == .rehearsal && model.enabled && model.note == .notTrusted)
    }

    @Test func liveFollowsTheSnapshotAndAClickWhileLiveIsTheStop() {
        let model = LiveSwitchModel(store: FakeExplanation(seen: true))
        model.snapshot(Self.snap(.working(app: "Notes"), mode: .live))
        #expect(model.state == .live)
        let off = LiveClickTests.press(facts: nil)  // lowering needs no click rule
        #expect(model.click(down: off, up: off) == [.stop])
        model.snapshot(Self.snap())  // the tree ended; a fresh Rehearsal tree
        #expect(model.state == .rehearsal)
    }

    @Test func aRequestedGrantShowsTurningOn() {
        let model = LiveSwitchModel(store: FakeExplanation(seen: true))
        model.snapshot(Self.snap(.stopping, requested: true))
        #expect(model.state == .turningOn)
    }

    @Test func notReadyIsShownButNotEnabled() {
        let model = LiveSwitchModel(store: FakeExplanation(seen: true))
        model.snapshot(Self.snap(.working(app: "Notes")))
        #expect(model.state == .rehearsal && !model.enabled)
        #expect(Self.click(model).isEmpty)
    }

    @Test func theDefaultsStoreKeepsOnlyTheExplanationFact() {
        #expect(DefaultsExplanationStore.key == "HCLiveExplanationSeen")
    }
}
