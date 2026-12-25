import Foundation
import Testing

@testable import HCAppCore

/// ADR 0083 spoken barge-in: with the client's mic cancelling echo, the user's words over Housefly's voice stop it at
/// once and become the next input; Housefly's own words (what leaks past echo cancellation) are dropped and cut out
/// of the final. With the raw mic the PTTSpeak guard stays. Fakes only.
@Suite struct PTTBargeInTests {
    typealias Rig = PTTModelTests.Rig
    typealias Tap = PTTModelTests
    static let answer = "The Burj Khalifa is 828 metres tall and has 163 floors."

    final class Stops {
        var count = 0
    }

    static func listening(_ rig: Rig, _ n: Int, _ echo: AppChannelCodec.MicEcho?) {
        rig.bar.driver.perform(
            rig.ptt.voice(
                .mic(AppChannelCodec.Mic(id: Tap.utt(n), state: .listening, reason: nil, echo: echo))))
    }

    /// Listening with echo cancellation, one command done (utterance 2 open), then Housefly starts speaking: the
    /// open utterance is cancelled and utterance 3 hears from the start of speech.
    static func speaking(_ echo: AppChannelCodec.MicEcho? = .cancelled) -> (Rig, Stops) {
        let rig = Rig()
        let stops = Stops()
        rig.ptt.stopSpeech = { stops.count += 1 }
        rig.press()
        listening(rig, 1, echo)
        Tap.say(rig, 1, "open notes")
        listening(rig, 2, echo)
        rig.bar.driver.perform(rig.ptt.speakingStarted(Self.answer))
        if echo == .cancelled {
            rig.mic(.cancelled, Tap.utt(2))
            listening(rig, 3, echo)
        }
        return (rig, stops)
    }

    @Test func echoCancelledSpeechStartsAFreshUtterance() {
        let rig = Rig()
        rig.press()
        Self.listening(rig, 1, .cancelled)
        #expect(rig.ptt.echoCancelled)
        let effects = rig.ptt.speakingStarted(Self.answer)
        #expect(effects == [.send(.listen(id: Tap.utt(1), op: .cancel, app: nil))])
    }

    @Test func atlasOwnWordsAreDroppedAndNeverShown() {
        let (rig, stops) = Self.speaking()
        let before = rig.sent.count
        rig.heard("the Burj Khalifa", final: false, Tap.utt(3))
        rig.heard("the Burj Khalifa is 828 metres tall", final: false, Tap.utt(3))
        rig.heard("the Burj Khalifa is 828 metres tall", final: true, Tap.utt(3))
        #expect(rig.sent.count == before && stops.count == 0 && rig.ptt.speaking)
        #expect(rig.bar.model.heard == nil)
    }

    @Test func theUsersFirstWordsStopTheSpeechAtOnceAndBecomeTheNextInput() {
        let (rig, stops) = Self.speaking()
        rig.heard("the Burj Khalifa is", final: false, Tap.utt(3))  // echo first
        #expect(stops.count == 0)
        rig.heard("the Burj Khalifa is open Safari", final: false, Tap.utt(3))  // two words: not yet (MEDIUM)
        #expect(stops.count == 0)
        // the first partial with three of the user's words
        rig.heard("the Burj Khalifa is open Safari and", final: false, Tap.utt(3))
        #expect(stops.count == 1 && !rig.ptt.speaking)  // stopped on that partial, not after the final
        #expect(rig.bar.model.heard == "open Safari and")  // Housefly's words cut out of the caption
        rig.heard("the Burj Khalifa is open Safari and play music", final: false, Tap.utt(3))
        #expect(stops.count == 1)
        rig.mic(.finishing, Tap.utt(3))
        rig.heard("the Burj Khalifa is open Safari and play music", final: true, Tap.utt(3))
        let last = rig.sent.last
        guard case .followUp(_, let text, _, _)? = last else {
            Issue.record("nothing sent: \(String(describing: last))")
            return
        }
        #expect(text == "open Safari and play music")
        // still listening
        #expect(rig.listens.contains(.listen(id: Tap.utt(3), op: .cancel, app: nil)) == false)
    }

    @Test func stopOverHouseflyStopsOnlyTheSpeech() {
        let (rig, stops) = Self.speaking()
        rig.heard("stop", final: false, Tap.utt(3))
        #expect(stops.count == 1)
        rig.heard("stop", final: true, Tap.utt(3))
        #expect(rig.bar.model.pending != nil && rig.bar.stops == 0 && rig.ptt.handsFree)  // the task runs on
        #expect(rig.bar.model.voiceHint?.text == AppText.stoppedTalking)
    }

    @Test func aStrayWordIsNotABargeIn() {
        let (rig, stops) = Self.speaking()
        rig.heard("yeah", final: false, Tap.utt(3))
        rig.heard("um", final: false, Tap.utt(3))
        #expect(stops.count == 0 && rig.ptt.speaking)
    }

    @Test func noGraceAfterSpeechEndsOnItsOwn() {
        let (rig, _) = Self.speaking()
        let effects = rig.ptt.speakingEnded()
        #expect(effects.isEmpty)  // no cancel: the open utterance keeps listening
        rig.clock += 0.1
        rig.heard("open calendar", final: false, Tap.utt(3))
        rig.mic(.finishing, Tap.utt(3))
        rig.heard("open calendar", final: true, Tap.utt(3))
        #expect(
            rig.sent.last.map { if case .followUp(_, "open calendar", _, _) = $0 { true } else { false } }
                == true)
    }

    @Test func theTailOfHouseflyWordsJustAfterItEndsIsStillCutOut() {
        let (rig, _) = Self.speaking()
        _ = rig.ptt.speakingEnded()
        rig.clock += 0.2  // inside the tail
        rig.heard("and has 163 floors", final: false, Tap.utt(3))
        #expect(rig.bar.model.heard == nil)
        rig.clock += 1
        rig.heard("and has 163 floors open mail", final: false, Tap.utt(3))
        #expect(rig.bar.model.heard == "open mail")
    }

    @Test func theRawMicKeepsTheGuard() {
        let (rig, stops) = Self.speaking(.raw)
        let before = rig.sent.count
        rig.heard("open Safari right now", final: false, Tap.utt(2))
        rig.heard("open Safari right now", final: true, Tap.utt(2))
        #expect(stops.count == 0 && rig.ptt.speaking && rig.sent.count == before)
        #expect(rig.ptt.speakingEnded() == [.send(.listen(id: Tap.utt(2), op: .cancel, app: nil))])
    }

    @Test func aFallbackToTheRawMicMidSpeechRestoresTheGuard() {
        let (rig, stops) = Self.speaking()
        Self.listening(rig, 3, .raw)  // the client's voice processing gave only silence
        rig.heard("open Safari right now", final: false, Tap.utt(3))
        #expect(stops.count == 0 && rig.ptt.speaking)
    }

    @Test func aMicThatDoesNotSayIsTheRawMic() {
        let (rig, stops) = Self.speaking(nil)
        #expect(!rig.ptt.echoCancelled)
        rig.heard("open Safari right now", final: false, Tap.utt(2))
        #expect(stops.count == 0)
    }

    @Test func aFallbackToTheRawMicJustAfterSpeechAppliesTheRawGuard() {  // security pass MEDIUM
        let (rig, _) = Self.speaking()
        _ = rig.ptt.speakingEnded()
        rig.clock += 0.1  // Housefly's words may still be in the room
        let before = rig.listens.count
        Self.listening(rig, 3, .raw)
        #expect(rig.listens.count == before + 1)  // the utterance that heard them is cancelled
        #expect(rig.listens.last == .listen(id: Tap.utt(3), op: .cancel, app: nil))
        rig.heard("open Safari right now", final: false, Tap.utt(3))
        #expect(rig.bar.model.heard == nil)
    }
}
