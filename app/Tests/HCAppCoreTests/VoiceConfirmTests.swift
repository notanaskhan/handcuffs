import Foundation
import Testing

@testable import HCAppCore

/// ADR 0083 voice confirmation: which cards voice may answer, the question, the closed yes / no set, the card
/// model's spoken reply, and the listening side (answer, re-ask once, then no). Fakes only.
/// Send cards are click-only in the product (`VoiceConfirm.sendVoiceEnabled` is false: no trusted recipient
/// yet); the send phrasing and listening tests pass `sendVoice: true` to keep those rules tested.
@Suite struct VoiceConfirmTests {
    @Test func sendCardsAreClickOnlyInTheProduct() throws {
        #expect(!VoiceConfirm.sendVoiceEnabled)
        #expect(VoiceConfirm.ask(try Self.card(Self.send)) == nil)
    }

    typealias Rules = [String]

    static func card(
        _ rules: Rules, tier: AppChannelCodec.ConfirmTier = .must, moreWhy: Int = 0, target: String = "Anas",
        text: String = "Happy birthday Anas, see you tonight", action: String? = nil
    ) throws -> AppChannelCodec.ConfirmShow {
        let s = try ConfirmCodecTests.show()
        return AppChannelCodec.ConfirmShow(
            card: s.card, task: s.task, actionID: s.actionID, decisionID: s.decisionID, tier: tier,
            limitMs: tier == .must ? AppChannelCodec.mustLimitMs : AppChannelCodec.headsUpLimitMs,
            action: action ?? s.action, why: rules.map { AppChannelCodec.Why(ruleID: $0, text: nil) },
            moreWhy: moreWhy,
            launch: nil, agentID: s.agentID, agentName: s.agentName, bundleID: "com.apple.MobileSMS",
            appName: "Messages", target: target, text: text, lines: 1, chars: text.count, waiting: 0)
    }

    static let send = ["always_confirm.send", "name_floor.send"]
    static let cardID = "cnf_A1b2C3d4E5f6G7h8J9k0"
    static let trash = ["always_confirm.delete"]

    @Test func onlyMustApproveSendsAndTrashesAreAskedByVoice() throws {
        #expect(VoiceConfirm.kind(try Self.card(Self.send)) == .send)
        #expect(VoiceConfirm.kind(try Self.card(Self.trash)) == .delete)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.spend"])) == nil)  // payment: never by voice
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send", "name_floor.pay"])) == nil)
        #expect(VoiceConfirm.kind(try Self.card(["name_floor.submit"])) == nil)  // a Submit can be a checkout
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.grant"])) == nil)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send", "always_confirm.newline"])) == nil)
        // hidden reasons
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send"], moreWhy: 1)) == nil)
        #expect(VoiceConfirm.kind(try Self.card(["always_confirm.send"], tier: .headsUp)) == nil)
        #expect(VoiceConfirm.kind(try Self.card([])) == nil)
    }

    @Test func theQuestionNamesWhatGoesWhereAndHasNoAnswerWords() throws {  // B1, B3
        let ask = try #require(VoiceConfirm.ask(try Self.card(Self.send), sendVoice: true))
        #expect(ask.question.hasPrefix("Send \u{2018}Happy birthday Anas, see you"))
        #expect(ask.question.hasSuffix("…\u{2019} to Anas in Messages?"))
        #expect(ask.again.hasSuffix(ask.question) && ask.caption == AppText.cardSaySend)
        let named = try #require(VoiceConfirm.ask(try Self.card(Self.send), appName: "Mail", sendVoice: true))
        #expect(named.question.hasSuffix(" to Anas in Mail?"))  // the bundle's name first
        for line in [ask.question, ask.again] {
            let words = ReplyEcho.words(line)
            #expect(!words.contains("yes") && !words.contains("cancel") && !words.contains("it"), "\(line)")
        }
        let trash = try #require(VoiceConfirm.ask(try Self.card(Self.trash, action: "file trash 14")))
        #expect(trash.question == "Move 14 items to the Trash?" && trash.kind == .delete)
    }

    @Test func noRecipientOrNoCountIsClickOnly() throws {  // B3
        #expect(VoiceConfirm.ask(try Self.card(Self.send, target: ""), sendVoice: true) == nil)
        #expect(VoiceConfirm.ask(try Self.card(Self.send, target: "Send"), sendVoice: true) == nil)
        #expect(VoiceConfirm.ask(try Self.card(Self.send, target: "Message body"), sendVoice: true) == nil)
        #expect(VoiceConfirm.ask(try Self.card(Self.trash)) == nil)  // a delete control: no count
        #expect(VoiceConfirm.ask(try Self.card(Self.trash, action: "file trash 0")) == nil)
        #expect(
            VoiceConfirm.ask(try Self.card(Self.send, text: ""), sendVoice: true)?.question
                == "Send this to Anas in Messages?"
        )
    }

    @Test func onlyDeliberatePhrasesNamingTheActionAnswerYes() {  // B2
        for yes in [
            "Send it.", "yes, send it", "Yes, send", "Housefly, send it", "Atlas, send it", "um send it",
            "envíalo",
            "ja, schick es",
        ] {
            #expect(VoiceConfirm.answer(yes, kind: .send) == .yes, "\(yes)")
        }
        for bare in [
            "yes", "ok", "okay", "sure", "yeah", "yep", "go", "go ahead", "si", "ja", "да", "是", "send",
        ] {
            #expect(VoiceConfirm.answer(bare, kind: .send) == .unclear, "\(bare)")
        }
        #expect(VoiceConfirm.answer("delete it", kind: .delete) == .yes)
        #expect(VoiceConfirm.answer("send it", kind: .delete) == .unclear)  // the phrase names this action
        #expect(VoiceConfirm.answer("delete it", kind: .send) == .unclear)
        for no in ["No.", "cancel", "stop", "don't", "no thanks", "nein"] {
            #expect(VoiceConfirm.answer(no, kind: .send) == .no, "\(no)")
        }
        #expect(VoiceConfirm.answer("um", kind: .send) == .nothing)
    }

    @Test func theCardModelTakesASpokenYesOnlyWhenArmedForThatCard() throws {
        let show = try Self.card(Self.trash, action: "file trash 14")  // send cards are click-only
        let model = ConfirmCardModelTests.shown(show)
        #expect(model.spoken(card: show.card, true).isEmpty)  // not armed: the brain's dwell
        _ = model.tick(now: 1.6)
        #expect(model.spoken(card: "cnf_Z9y8X7w6V5u4T3s2R1q0", true).isEmpty)  // another card's answer
        let sent = ConfirmCardModelTests.sent(model.spoken(card: show.card, true))
        #expect(sent == [ConfirmCardModelTests.reply(.yes)])
        #expect(model.spoken(card: show.card, false).isEmpty)  // one reply per card
        let early = ConfirmCardModelTests.shown(show)
        #expect(
            ConfirmCardModelTests.sent(early.spoken(card: show.card, false)) == [
                ConfirmCardModelTests.reply(.no)
            ])
    }

    @Test func theCardModelNeverTakesVoiceForOtherCards() throws {
        for show in [
            try Self.card(["always_confirm.spend"]), try Self.card(Self.send, target: "Send"),
            try Self.card(["name_floor.submit"]),
        ] {
            let model = ConfirmCardModelTests.shown(show)
            _ = model.tick(now: 1.6)
            #expect(
                model.spoken(card: show.card, true).isEmpty && model.spoken(card: show.card, false).isEmpty)
        }
    }
}
