import Foundation
import Testing

@testable import HCAppCore

/// ADR 0068 amendment 2026-12-24 (general-agent.md § 3/§ 6): listening is a switch. One press on, a press or
/// "stop listening" off; no time limit; off when the Mac locks or sleeps and never back on by itself; the mic
/// indicator shows for the whole time it is on; a press while Atlas speaks only cuts the speech off. Fakes only.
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

    @Test func aPressWhileAtlasSpeaksOnlyCutsItOff() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "what time is it in Tokyo")
        rig.ptt.speakingStarted()
        rig.mic(.listening, Tap.utt(2))
        rig.clock += 2
        rig.press()
        #expect(!rig.ptt.speaking && rig.ptt.handsFree)  // listening stays on
        #expect(rig.listens.last == .listen(id: Tap.utt(2), op: .cancel, app: nil))
        #expect(rig.ptt.speakingEnded().isEmpty)  // the speaker's own end afterwards adds nothing
        rig.mic(.cancelled, Tap.utt(2))
        rig.clock += 0.2  // no echo grace after a barge-in: the user's next words count at once
        Tap.say(rig, 3, "and in London")
        #expect(rig.sent.last == Tap.follow(2, "and in London", follows: 1))
    }
}
