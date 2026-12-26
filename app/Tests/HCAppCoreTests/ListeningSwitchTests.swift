import Foundation
import Testing

@testable import HCAppCore

/// ADR 0068 amendment 2026-12-24 (general-agent.md § 3/§ 6): listening is a switch. One press on, a press or
/// "stop listening" off; no time limit; off when the Mac locks or sleeps and never back on by itself; the mic
/// indicator shows for the whole time it is on; a press while Housefly speaks only cuts the speech off. Fakes only.
@Suite struct ListeningSwitchTests {
    typealias Rig = PTTModelTests.Rig
    typealias Tap = PTTModelTests

    @Test func theIndicatorStaysOnBetweenUtterances() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        #expect(rig.bar.model.voice != .off)
        rig.mic(.cancelled, Tap.utt(2))  // Esc: only this utterance ends
        #expect(rig.ptt.handsFree && rig.bar.model.voice != .off && rig.listens.last == Tap.start(3))
        #expect(Caption(mic: rig.bar.model.voice, heard: nil) != nil)  // the caption shows the mic
    }

    @Test func lockOrSleepTurnsListeningOffAndCancelsWhatWasHalfHeard() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening, Tap.utt(1))
        rig.heard("delete the old", final: false, Tap.utt(1))
        rig.bar.driver.perform(rig.ptt.systemSuspended())
        #expect(!rig.ptt.handsFree)
        #expect(rig.listens.last == .listen(id: Tap.utt(1), op: .cancel, app: nil))
        rig.heard("delete the old files", final: true, Tap.utt(1))  // late final: dropped
        rig.mic(.cancelled, Tap.utt(1))
        #expect(rig.tasks.isEmpty && rig.listens.count == 2)  // and no new utterance: never back on by itself
        #expect(rig.ptt.indicator == .off && rig.bar.model.voiceHint?.text == AppText.listeningOffLocked)
        rig.clock += 3600
        #expect(!rig.ptt.handsFree && rig.listens.count == 2)
        rig.press()  // only a press turns it on again
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(2))
    }

    @Test func suspendingWhileOffDoesNothing() {
        let rig = Rig()
        #expect(rig.ptt.systemSuspended().isEmpty && rig.bar.model.voiceHint == nil)
    }

    @Test func aPressWhileHouseflySpeaksOnlyCutsItOff() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "what time is it in Tokyo")
        rig.ptt.speakingStarted()
        rig.mic(.listening, Tap.utt(2))
        rig.clock += 2
        rig.press()
        #expect(!rig.ptt.speaking && rig.ptt.handsFree)  // listening stays on
        #expect(rig.bar.model.voiceHint?.text == AppText.stoppedTalking)
        #expect(rig.listens.last == .listen(id: Tap.utt(2), op: .cancel, app: nil))
        #expect(rig.ptt.speakingEnded().isEmpty)  // the speaker's own end afterwards adds nothing
        rig.mic(.cancelled, Tap.utt(2))
        rig.clock += 0.2  // no echo grace after a barge-in: the user's next words count at once
        Tap.say(rig, 3, "and in London")
        #expect(rig.sent.last == Tap.follow(2, "and in London", follows: 1))
    }
}

/// One progress display (general-agent.md § 9): the step trail is compact, its newest rows only.
@Suite struct CompactTrailTests {
    @Test func theTrailShowsOnlyTheNewestRows() {
        let steps = (1...7).map { StepFeed.Step(text: "step \($0)", status: $0 == 7 ? .current : .done) }
        let board = StepBoard(
            agent: "Housefly", tile: .acting, caption: nil, task: "t", steps: steps, ending: nil)
        #expect(board.trail.map(\.text) == ["step 5", "step 6", "step 7"])
        #expect(StepBoard.trailRows == 3)
    }
}

/// Phase A: the step column is click-through except under the user's own resting pointer.
@Suite struct PanelHoverTests {
    static let panel = CGRect(x: 1000, y: 700, width: 320, height: 120)

    @Test func onlyTheUsersOwnPointerMakesThePanelTakeClicks() {
        let on = CGPoint(x: 1100, y: 750)
        #expect(
            PanelHover.look(pointer: on, panel: Self.panel, lastUser: on)
                == .init(takesClicks: true, alpha: 1))
        // the agent warped there (the user's last event was elsewhere): click-through and hidden for the click
        #expect(
            PanelHover.look(pointer: on, panel: Self.panel, lastUser: CGPoint(x: 10, y: 10))
                == .init(takesClicks: false, alpha: 0))
        #expect(PanelHover.look(pointer: on, panel: Self.panel, lastUser: nil).takesClicks == false)
        let off = CGPoint(x: 10, y: 10)
        #expect(
            PanelHover.look(pointer: off, panel: Self.panel, lastUser: off)
                == .init(takesClicks: false, alpha: 1))
    }

    @Test func aWarpIsNotTheUsersMoveAndARealMoveIs() {
        var tracker = PanelHover.Tracker()
        let start = CGPoint(x: 10, y: 10)
        let onPanel = CGPoint(x: 1100, y: 750)
        tracker.tick(pointer: start, hidMoveAge: 0.02)  // the user moved
        #expect(tracker.lastUser == start)
        tracker.tick(pointer: onPanel, hidMoveAge: 5)  // jumped with no HID move: the agent's warp
        #expect(tracker.lastUser == start)
        #expect(PanelHover.look(pointer: onPanel, panel: Self.panel, lastUser: tracker.lastUser).alpha == 0)
        tracker.tick(pointer: onPanel, hidMoveAge: 0.01)  // a jiggle in place is no move
        #expect(tracker.lastUser == start)
        tracker.tick(pointer: CGPoint(x: 1101, y: 750), hidMoveAge: 0.01)  // the user moved onto it
        #expect(
            PanelHover.look(pointer: CGPoint(x: 1101, y: 750), panel: Self.panel, lastUser: tracker.lastUser)
                .takesClicks)
    }

    @Test func theAgentsPostedClicksNeverReachOurButtons() {
        #expect(PanelHover.dropsAgentClick(userData: PanelHover.agentMarker))
        #expect(PanelHover.dropsAgentClick(userData: nil))  // unreadable: dropped
        #expect(!PanelHover.dropsAgentClick(userData: 0))  // the user's hardware click
    }
}
