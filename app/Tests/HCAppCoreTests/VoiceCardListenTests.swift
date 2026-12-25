import Foundation
import Testing

@testable import HCAppCore

/// ADR 0083 voice confirmation, the listening side after the security pass: only with echo cancellation, only an
/// utterance opened after the question ended, never Housefly's own words, bound to the card. Fakes only.
@Suite struct VoiceCardListenTests {
    typealias Rig = PTTModelTests.Rig
    typealias Tap = PTTModelTests

    final class Card {
        var ask: VoiceConfirm.Ask?
        var answers: [(String, Bool)] = []
        var asked: [String] = []
        var accepts = true
    }

    static func listening(_ rig: Rig, _ n: Int, _ echo: AppChannelCodec.MicEcho? = .cancelled) {
        PTTBargeInTests.listening(rig, n, echo)
    }

    static func say(_ rig: Rig, _ n: Int, _ text: String, _ echo: AppChannelCodec.MicEcho? = .cancelled) {
        listening(rig, n, echo)
        rig.heard(text, final: false, Tap.utt(n))
        rig.mic(.finishing, Tap.utt(n))
        rig.heard(text, final: true, Tap.utt(n))
        rig.mic(.finished, Tap.utt(n))
    }

    /// Listening (utterance 1 open, echo cancelled), the card shown and its question spoken to the end: utterance
    /// 1 was cancelled at the question's start, 2 opened, 2 cancelled at its end, 3 is open.
    static func asked(_ echo: AppChannelCodec.MicEcho? = .cancelled) throws -> (
        Rig, Card, PTTModel.CardSpeech?
    ) {
        let card = Card()
        let rig = Rig()
        rig.ptt.cardAsk = { card.ask }
        rig.bar.model.cardUp = { card.ask != nil }  // the task bar refuses submits while it is up
        rig.ptt.answerCard = { id, yes in
            guard card.accepts, id == card.ask?.card else { return false }
            card.answers.append((id, yes))
            card.ask = nil
            return true
        }
        rig.ptt.askAgain = { card.asked.append($0.again) }
        rig.press()
        listening(rig, 1, echo)
        card.ask = VoiceConfirm.ask(try VoiceConfirmTests.card(VoiceConfirmTests.send), sendVoice: true)
        let speech = rig.ptt.cardShown(try #require(card.ask))
        guard case .question(let text)? = speech else { return (rig, card, speech) }
        rig.bar.driver.perform(rig.ptt.speakingStarted(text, card: card.ask?.card))
        rig.mic(.cancelled, Tap.utt(1))
        listening(rig, 2)
        rig.clock += 2
        rig.bar.driver.perform(rig.ptt.speakingEnded())
        rig.mic(.cancelled, Tap.utt(2))
        rig.clock += 1  // past the echo tail
        return (rig, card, speech)
    }

    @Test func aDeliberatePhraseAfterTheQuestionAnswersThatCard() throws {
        let (rig, card, _) = try Self.asked()
        #expect(rig.listens.contains(.listen(id: Tap.utt(2), op: .cancel, app: nil)))  // B1: fresh after it
        Self.say(rig, 3, "yes, send it")
        #expect(card.answers.map(\.1) == [true] && card.answers.first?.0 == VoiceConfirmTests.cardID)
        #expect(rig.sent.isEmpty && rig.bar.model.voiceHint?.text == AppText.cardYes && rig.ptt.handsFree)
    }

    @Test func theUtteranceOpenWhileTheQuestionWasSpokenNeverAnswers() throws {
        let (rig, card, _) = try Self.asked()
        // the late final of the utterance that heard the question (cancelled): dropped
        rig.heard("send it", final: true, Tap.utt(2))
        #expect(card.answers.isEmpty)
    }

    @Test func aBareYesIsNotAnAnswer() throws {  // B2
        let (rig, card, _) = try Self.asked()
        Self.say(rig, 3, "okay")
        #expect(card.answers.isEmpty && card.asked.count == 1)
    }

    @Test func theRawMicNeverTakesASpokenAnswer() throws {  // B2
        let (rig, card, speech) = try Self.asked(.raw)
        #expect(speech == .clickOnly(AppText.cardClickOnly))
        Self.say(rig, 1, "yes send it", .raw)
        #expect(card.answers.isEmpty && card.asked.isEmpty && rig.sent.isEmpty)
    }

    @Test func aCardNeverAskedTakesNoAnswer() throws {  // MEDIUM: listening turned on while it was up
        let card = Card()
        let rig = Rig()
        rig.ptt.cardAsk = { card.ask }
        rig.ptt.answerCard = { id, yes in
            card.answers.append((id, yes))
            return true
        }
        card.ask = VoiceConfirm.ask(try VoiceConfirmTests.card(VoiceConfirmTests.send))
        rig.press()
        Self.say(rig, 1, "send it")
        #expect(card.answers.isEmpty)
    }

    @Test func atlasOwnWordsInTheFinalAreDropped() throws {  // B1
        let (rig, card, _) = try Self.asked()
        Self.say(rig, 3, "happy birthday anas see you")
        #expect(card.answers.isEmpty && card.asked.isEmpty)
    }

    @Test func anythingElseReAsksOnceThenCancels() throws {
        let (rig, card, _) = try Self.asked()
        Self.say(rig, 3, "what was that again")
        #expect(card.answers.isEmpty && card.asked.count == 1 && card.asked[0].hasPrefix("Sorry"))
        Self.say(rig, 4, "hmm maybe later perhaps")
        #expect(card.answers.map(\.1) == [false] && card.asked.count == 1)
        #expect(rig.bar.model.voiceHint?.text == AppText.cardGaveUp && rig.sent.isEmpty)
    }

    @Test func noAnswersNoAndFillerDoesNothing() throws {
        let (rig, card, _) = try Self.asked()
        Self.say(rig, 3, "um")
        #expect(card.answers.isEmpty && card.asked.isEmpty)
        Self.say(rig, 4, "no")
        #expect(card.answers.map(\.1) == [false] && rig.bar.stops == 0)
    }

    @Test func stopListeningStillWorks() throws {
        let (rig, card, _) = try Self.asked()
        Self.say(rig, 3, "stop listening")
        #expect(card.answers.isEmpty && !rig.ptt.handsFree)
    }

    @Test func aYesBeforeTheCardArmsCountsAsAMiss() throws {
        let (rig, card, _) = try Self.asked()
        card.accepts = false
        Self.say(rig, 3, "send it")
        #expect(card.answers.isEmpty && card.asked.count == 1)
    }
}
