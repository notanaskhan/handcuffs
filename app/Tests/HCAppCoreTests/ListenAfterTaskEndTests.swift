import Foundation
import Testing

@testable import HCAppCore

/// Human 2026-12-25: "if the agent fails at a task and stops, it doesn't listen to me beyond that". Listening is a
/// switch (general-agent.md § 6): no task end of any kind turns it off; only a press, "stop listening", a Stop,
/// lock/sleep or the mic / Private mode refusing do (PTTResume.swift). Fakes only.
@Suite struct ListenAfterTaskEndTests {
    typealias Rig = PTTModelTests.Rig
    typealias Tap = PTTModelTests

    static func id(_ n: Int) -> String { TaskStreamTests.id(n) }

    /// Hands-free on, a first task sent and ended with `outcome`/`reason`.
    static func ended(_ outcome: AppChannelCodec.Outcome, _ reason: AppChannelCodec.Reason?) -> Rig {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.bar.model.snapshot(BarRig.snap(.working(app: "Notes")))
        rig.bar.model.task(result(id(1), outcome, reason))
        rig.bar.model.snapshot(BarRig.snap(.ready))
        rig.clock += 3
        return rig
    }

    static let ends: [(AppChannelCodec.Outcome, AppChannelCodec.Reason?)] = [
        (.failed, .gaveUp), (.failed, .internal), (.failed, .selfTarget), (.failed, .clientLost),
        (.cancelled, nil), (.stopped, nil), (.partial, .stepsFailed), (.done, nil),
    ]

    @Test(arguments: 0..<ends.count)
    func anyTaskEndKeepsListeningAndTheNextRequestIsHeard(_ index: Int) {
        let (outcome, reason) = Self.ends[index]
        let rig = Self.ended(outcome, reason)
        #expect(rig.ptt.handsFree && rig.ptt.indicator != .off)
        #expect(rig.listens.last == Tap.start(2))
        Tap.say(rig, 2, "open the downloads folder")
        #expect(rig.sent.last == Tap.follow(2, "open the downloads folder", follows: 1))
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(3))
    }

    @Test func theFailureCardsTryAgainBarNeverTurnsListeningOff() {
        let rig = Self.ended(.failed, .gaveUp)
        rig.bar.model.snapshot(BarRig.snap(.ready, mode: .live))
        rig.bar.open()  // "Try again" reopens the bar with the last task
        Tap.say(rig, 2, "try that again please")
        #expect(rig.sent.count == 2 && !rig.bar.model.isOpen)  // a Live submit closes the bar…
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(3))  // …and listening goes on
        rig.bar.open()
        // the user closes it: only that utterance is cancelled
        rig.bar.driver.perform(rig.bar.model.escape())
        #expect(rig.ptt.handsFree && rig.listens.last == .listen(id: Tap.utt(3), op: .cancel, app: nil))
        rig.mic(.cancelled, Tap.utt(3))
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(4))
    }

    @Test func aTargetAppThatQuitNeverTurnsListeningOff() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "quit notes")
        rig.bar.workspace.dead = [Apps.notes.pid]  // the task quit it
        rig.bar.workspace.front = Apps.us  // and our own panel is in front
        rig.bar.model.task(result(Self.id(1), .failed, .gaveUp))
        rig.clock += 3
        Tap.say(rig, 2, "open the calendar")  // refused: the app is gone; the caption says so
        #expect(rig.sent.count == 1 && rig.bar.model.notice == AppText.targetGone)
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(3))  // still listening
        rig.bar.workspace.front = Apps.fixture
        rig.clock += 3
        Tap.say(rig, 3, "open the calendar")
        #expect(rig.sent.last == Tap.follow(2, "open the calendar", follows: 1, app: Apps.fixture.bundleID))
        #expect(rig.listens.last == Tap.start(4, app: Apps.fixture.bundleID))
    }

    @Test func aSpokenResultEndingResumesListening() {
        let rig = Self.ended(.partial, .stepsFailed)
        rig.ptt.speakingStarted("I couldn't finish that in Notes.")
        rig.mic(.listening, Tap.utt(2))
        rig.heard("i couldn't finish that", final: false, Tap.utt(2))  // its own voice: dropped
        #expect(rig.bar.model.heard == nil)
        rig.bar.driver.perform(rig.ptt.speakingEnded())
        rig.mic(.cancelled, Tap.utt(2))
        rig.clock += 2
        Tap.say(rig, 3, "open the downloads folder")
        #expect(rig.sent.last == Tap.follow(2, "open the downloads folder", follows: 1))
        #expect(rig.ptt.handsFree)
    }

    @Test func aSpeakerThatNeverReportsItsEndCannotDeafenListening() {
        let rig = Self.ended(.failed, .gaveUp)
        var cut = 0
        rig.ptt.stopSpeech = { cut += 1 }
        let text = "I couldn't finish that in Notes."
        rig.ptt.speakingStarted(text)
        rig.scheduler.advance(PTTModel.speechGuardSeconds(text) - 0.1)
        #expect(rig.ptt.speaking)
        rig.scheduler.advance(0.2)
        #expect(!rig.ptt.speaking && cut == 1 && rig.ptt.handsFree)
        rig.mic(.cancelled, Tap.utt(2))
        rig.clock += 2
        Tap.say(rig, 3, "open the downloads folder")
        #expect(rig.sent.last == Tap.follow(2, "open the downloads folder", follows: 1))
    }

    @Test func aTreeThatEndsWithoutAStopResumesListeningWhenTheNextIsReady() {
        let rig = Self.ended(.failed, .clientLost)
        rig.bar.driver.perform(rig.ptt.treeEnded(stopped: false))
        #expect(rig.ptt.handsFree && rig.ptt.phase == .idle)
        rig.bar.model.snapshot(BarRig.snap(.starting))
        #expect(rig.ptt.hostChanged(.starting).isEmpty)
        rig.bar.model.snapshot(BarRig.snap(.ready))
        rig.bar.driver.perform(rig.ptt.hostChanged(.ready))
        #expect(rig.listens.last == Tap.start(3))
        rig.bar.driver.perform(rig.ptt.hostChanged(.ready))  // once
        #expect(rig.listens.filter { $0 == Tap.start(4) }.isEmpty)
        let gone = Self.ended(.failed, .clientLost)
        gone.bar.driver.perform(gone.ptt.treeEnded(stopped: false))
        gone.bar.driver.perform(gone.ptt.hostChanged(.failed(.wontStart)))
        #expect(!gone.ptt.handsFree && gone.bar.model.voiceHint?.text == AppText.listeningOff)
    }

    @Test func aStopStillEndsListening() {  // ADR 0068: a Stop ends the tree, and listening with it
        let rig = Self.ended(.failed, .gaveUp)
        rig.bar.driver.perform(rig.ptt.treeEnded(stopped: true))
        rig.bar.driver.perform(rig.ptt.hostChanged(.ready))
        #expect(!rig.ptt.handsFree && rig.listens.last == Tap.start(2))
    }

    @Test func aSpeechFailureIsRetriedAndAMicThatNeverStartsStillStops() {
        let rig = Self.ended(.failed, .gaveUp)
        rig.mic(.listening, Tap.utt(2))
        rig.clock += 30
        rig.mic(.speechFailed, Tap.utt(2))
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(3))
        for n in 3...(2 + PTTModel.maxQuickEnds) { rig.mic(.audioFailed, Tap.utt(n)) }
        #expect(!rig.ptt.handsFree && rig.bar.model.voiceHint?.text == AppText.voiceFailed)
    }

    @Test func aBusyRelayIsRetried() {
        let rig = Self.ended(.failed, .gaveUp)
        rig.mic(.refused, Tap.utt(2), .busy)
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(3) && !rig.bar.model.isOpen)
    }

    @Test func utterancesTheAppCancelledItselfAreNotQuickEnds() {
        let rig = Self.ended(.done, nil)
        for n in 2...(2 + PTTModel.maxQuickEnds) {
            rig.ptt.speakingStarted("Done.")  // the raw mic: speech drops; its end cancels the utterance
            rig.bar.driver.perform(rig.ptt.speakingEnded())
            rig.mic(.cancelled, Tap.utt(n))
        }
        #expect(rig.ptt.handsFree && rig.listens.last == Tap.start(3 + PTTModel.maxQuickEnds))
    }
}
