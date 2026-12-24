import Foundation
import Testing

@testable import HCAppCore

/// ADR 0083 voice confirmation: which cards voice may answer, the question, the closed yes / no set, the card
/// model's spoken reply, and the listening side (answer, re-ask once, then no). Fakes only.
@Suite struct VoiceConfirmTests {
    typealias Rules = [String]

    static func card(_ rules: Rules, tier: AppChannelCodec.ConfirmTier = .must, moreWhy: Int = 0) throws
        -> AppChannelCodec.ConfirmShow
    {
        let s = try ConfirmCodecTests.show()
        return AppChannelCodec.ConfirmShow(
            card: s.card, task: s.task, actionID: s.actionID, decisionID: s.decisionID, tier: tier,
            limitMs: tier == .must ? AppChannelCodec.mustLimitMs : AppChannelCodec.headsUpLimitMs,
            action: s.action, why: rules.map { AppChannelCodec.Why(ruleID: $0, text: nil) }, moreWhy: moreWhy,
            launch: nil, agentID: s.agentID, agentName: s.agentName, bundleID: "com.apple.MobileSMS",
            appName: "Messages", target: "Send", text: s.text, lines: s.lines, chars: s.chars, waiting: 0)
    }

    @Test func onlyMustApproveSendsAndDeletesAreAskedByVoice() throws {
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send", "name_floor.send"])) == .send)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.delete"])) == .delete)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.spend"])) == nil)  // payment: never by voice
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send", "name_floor.pay"])) == nil)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.grant"])) == nil)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send", "always_confirm.newline"])) == nil)
        // hidden reasons
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send"], moreWhy: 1)) == nil)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send"], tier: .headsUp)) == nil)
        #expect(VoiceConfirm.kind(try Self.card([])) == nil)
    }

    @Test func theQuestionNamesTheAppAndAsksForYesOrNo() throws {
        let ask = try #require(VoiceConfirm.ask(try Self.card(["always_confirm.send"])))
        #expect(ask.question == "Send this in Messages? Say yes or no.")
        #expect(ask.again == "Sorry, I didn't catch that. Send this in Messages? Say yes or no.")
        #expect(
            VoiceConfirm.question(try Self.card(["always_confirm.delete"]))
                == "Delete this in Messages? Say yes or no.")
    }

    @Test func answersAreAClosedSetOfWholeUtterances() {
        for yes in ["Yes.", "yeah", "OK", "go ahead", "Send it!", "Atlas, yes", "um yes", "oui", "sí"] {
            #expect(VoiceConfirm.answer(yes) == .yes, "\(yes)")
        }
        for no in ["No.", "cancel", "stop", "don't", "no thanks", "nein"] {
            #expect(VoiceConfirm.answer(no) == .no, "\(no)")
        }
        #expect(VoiceConfirm.answer("yes and also delete everything") == .unclear)
        #expect(VoiceConfirm.answer("what is it") == .unclear)
        #expect(VoiceConfirm.answer("um") == .nothing && VoiceConfirm.answer("") == .nothing)
    }

    @Test func theCardModelTakesASpokenYesOnlyWhenArmedAndANoAnyTime() throws {
        let model = ConfirmCardModelTests.shown(try Self.card(["always_confirm.send"]))
        #expect(model.spoken(true).isEmpty)  // not armed: the brain's dwell
        _ = model.tick(now: 1.6)
        let sent = ConfirmCardModelTests.sent(model.spoken(true))
        #expect(sent == [ConfirmCardModelTests.reply(.yes)])
        #expect(model.spoken(false).isEmpty)  // one reply per card
        let early = ConfirmCardModelTests.shown(try Self.card(["always_confirm.delete"]))
        #expect(ConfirmCardModelTests.sent(early.spoken(false)) == [ConfirmCardModelTests.reply(.no)])
    }

    @Test func theCardModelNeverTakesVoiceForOtherCards() throws {
        for rules in [["always_confirm.spend"], ["always_confirm.send", "always_confirm.newline"]] {
            let model = ConfirmCardModelTests.shown(try Self.card(rules))
            _ = model.tick(now: 1.6)
            #expect(model.spoken(true).isEmpty && model.spoken(false).isEmpty)
        }
    }
}

/// The listening side, with the card behind closures (as the wiring joins them).
extension VoiceConfirmTests {
    final class Card {
        var ask: VoiceConfirm.Ask?
        var answers: [Bool] = []
        var asked: [String] = []
        var accepts = true
    }

    static func listening(_ card: Card) -> PTTModelTests.Rig {
        let rig = PTTModelTests.Rig()
        rig.ptt.cardAsk = { card.ask }
        rig.ptt.answerCard = { yes in
            guard card.accepts else { return false }
            card.answers.append(yes)
            card.ask = nil
            return true
        }
        rig.ptt.askAgain = { card.asked.append($0) }
        rig.press()
        return rig
    }

    static func up(_ card: Card) throws {
        card.ask = VoiceConfirm.ask(try Self.card(["always_confirm.send"]))
    }

    @Test func aSpokenYesAnswersTheCardAndNothingIsSubmitted() throws {
        let card = Card()
        let rig = Self.listening(card)
        try Self.up(card)
        PTTModelTests.say(rig, 1, "yes, send it")
        #expect(card.answers == [true] && rig.sent.isEmpty)
        #expect(rig.bar.model.voiceHint?.text == AppText.cardYes)
        #expect(rig.ptt.handsFree)  // listening goes on
    }

    @Test func aSpokenNoAnswersNo() throws {
        let card = Card()
        let rig = Self.listening(card)
        try Self.up(card)
        PTTModelTests.say(rig, 1, "no")
        #expect(card.answers == [false] && rig.bar.stops == 0)
    }

    @Test func anythingElseReAsksOnceThenCancels() throws {
        let card = Card()
        let rig = Self.listening(card)
        try Self.up(card)
        PTTModelTests.say(rig, 1, "what was that again")
        #expect(card.answers.isEmpty && card.asked.count == 1 && card.asked[0].hasPrefix("Sorry"))
        PTTModelTests.say(rig, 2, "hmm maybe later perhaps")
        #expect(card.answers == [false] && card.asked.count == 1)
        #expect(rig.bar.model.voiceHint?.text == AppText.cardGaveUp && rig.sent.isEmpty)
    }

    @Test func fillerDoesNothingAndStopListeningStillWorks() throws {
        let card = Card()
        let rig = Self.listening(card)
        try Self.up(card)
        PTTModelTests.say(rig, 1, "um")
        #expect(card.answers.isEmpty && card.asked.isEmpty)
        PTTModelTests.say(rig, 2, "stop listening")
        #expect(card.answers.isEmpty && !rig.ptt.handsFree)
    }

    @Test func aYesBeforeTheCardArmsCountsAsAMiss() throws {
        let card = Card()
        card.accepts = false
        let rig = Self.listening(card)
        try Self.up(card)
        PTTModelTests.say(rig, 1, "yes")
        #expect(card.answers.isEmpty && card.asked.count == 1)
    }

    @Test func withNoVoiceCardSpeechIsATaskAsBefore() {
        let card = Card()
        let rig = Self.listening(card)
        PTTModelTests.say(rig, 1, "open notes")
        #expect(rig.sent.count == 1 && card.answers.isEmpty)
    }
}
