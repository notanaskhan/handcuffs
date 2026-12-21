import Foundation
import Testing

@testable import HCAppCore

/// F153 T2e, T3b, T4d, Rev 2 R3 (contract § 3): the pop-up's state machine on explicit time.
@Suite struct ConfirmCardModelTests {
    static func must() throws -> AppChannelCodec.ConfirmShow { try ConfirmCodecTests.show() }
    static func headsUp() throws -> AppChannelCodec.ConfirmShow {
        try ConfirmCodecTests.show("valid/confirm_show_heads_up.json")
    }

    static func sent(_ effects: [ConfirmCardModel.Effect]) -> [AppChannelCodec.AppMessage] {
        effects.compactMap { if case .send(let m) = $0 { m } else { nil } }
    }

    static func reply(_ answer: AppChannelCodec.ReplyAnswer) -> AppChannelCodec.AppMessage {
        .confirmReply(
            card: "cnf_A1b2C3d4E5f6G7h8J9k0", actionID: "act_1", decisionID: "dec_1", answer: answer)
    }

    /// A card on screen at t = 1.0 (presented at 0).
    static func shown(_ show: AppChannelCodec.ConfirmShow) -> ConfirmCardModel {
        let model = ConfirmCardModel()
        _ = model.show(show, now: 0)
        _ = model.visibility(true, now: 1.0)
        return model
    }

    @Test func aCardIsPresentedThenReportedShownAndArmsAfterTheDwell() throws {
        let model = ConfirmCardModel()
        #expect(model.show(try Self.must(), now: 0) == [.present(try Self.must())])
        let view = model.visibility(true, now: 1.0)
        #expect(Self.sent(view) == [.confirmView(card: "cnf_A1b2C3d4E5f6G7h8J9k0", state: .shown)])
        #expect(model.armedEpoch == nil)
        #expect(model.tick(now: 1.59).isEmpty && model.armedEpoch == nil)  // mutant M23
        #expect(model.tick(now: 1.6) == [.redraw] && model.armedEpoch == 1)
        #expect(ConfirmCardModel.armSeconds * 1000 >= 500 + 100)  // R14 b: above the brain's ARM_S
    }

    @Test func anAnswerBeforeArmingIsIgnoredAndOneReplyPerCard() throws {
        let model = Self.shown(try Self.must())
        #expect(model.answer(.yes, epoch: 1).isEmpty)
        _ = model.tick(now: 1.6)
        #expect(Self.sent(model.answer(.yes, epoch: 1)) == [Self.reply(.yes)])
        #expect(model.answer(.yes, epoch: 1).isEmpty && model.answer(.no, epoch: 1).isEmpty)
        #expect(model.tick(now: 60).isEmpty)  // answered: no expiry reply either
    }

    @Test func eachTierHasItsOwnButtons() throws {
        let must = Self.shown(try Self.must())
        _ = must.tick(now: 1.6)
        #expect(must.answer(.now, epoch: 1).isEmpty)
        #expect(Self.sent(must.answer(.no, epoch: 1)) == [Self.reply(.no)])
        let heads = Self.shown(try Self.headsUp())
        _ = heads.tick(now: 1.6)
        #expect(heads.answer(.yes, epoch: 1).isEmpty)
        #expect(Self.sent(heads.answer(.now, epoch: 1)) == [Self.reply(.now)])
    }

    @Test func mustExpiresAtThirtySecondsWithOneExpiredReplyAndAHeadsUpNever() throws {  // T2e, mutant M24
        let must = Self.shown(try Self.must())
        #expect(Self.sent(must.tick(now: 29.99)).isEmpty)
        #expect(Self.sent(must.tick(now: 30.0)) == [Self.reply(.expired)])
        #expect(Self.sent(must.tick(now: 31)).isEmpty)
        let heads = Self.shown(try Self.headsUp())
        for t in stride(from: 1.0, through: 60.0, by: 0.5) { #expect(Self.sent(heads.tick(now: t)).isEmpty) }
    }

    @Test func hiddenDisarmsAtOnceAndTheReShowArmsAgainLater() throws {  // R3, mutant M41
        let model = Self.shown(try Self.must())
        _ = model.tick(now: 1.6)
        let epoch = try #require(model.armedEpoch)
        let hide = model.visibility(false, now: 2.0)
        #expect(Self.sent(hide) == [.confirmView(card: "cnf_A1b2C3d4E5f6G7h8J9k0", state: .hidden)])
        #expect(model.armedEpoch == nil && model.answer(.yes, epoch: epoch).isEmpty)
        _ = model.visibility(true, now: 3.0)
        _ = model.tick(now: 3.3)
        #expect(model.armedEpoch == nil)  // 0.3 s after the re-show
        _ = model.tick(now: 3.6)
        let again = try #require(model.armedEpoch)
        #expect(again != epoch && model.answer(.yes, epoch: epoch).isEmpty)  // a click from before the hide
        #expect(Self.sent(model.answer(.yes, epoch: again)) == [Self.reply(.yes)])
    }

    @Test func aSecondCardWhileOneIsUpCancelsTheFirstAndShowsNeither() throws {  // T3b, mutant M33
        let model = Self.shown(try Self.must())
        var body = try ConfirmCodecTests.body("valid/confirm_show_must.json")
        body["card"] = "cnf_B1b2C3d4E5f6G7h8J9k0"
        guard case .confirmShow(let second) = try AppChannelCodec.decode(try ConfirmCodecTests.line(body))
        else {
            throw AppChannelCodec.Invalid(what: "fixture")
        }
        #expect(model.show(second, now: 2) == [.send(Self.reply(.cancel)), .hide, .invalid])
        #expect(!model.isUp)
    }

    @Test func closesAndHides() throws {  // T4d
        let model = Self.shown(try Self.must())
        #expect(model.close(card: "cnf_Z1b2C3d4E5f6G7h8J9k0", reason: .approved).isEmpty)
        #expect(model.isUp)
        #expect(model.close(card: "cnf_A1b2C3d4E5f6G7h8J9k0", reason: .declined) == [.hide] && !model.isUp)
        let stopped = Self.shown(try Self.must())
        // any card: all
        #expect(stopped.close(card: "cnf_Z1b2C3d4E5f6G7h8J9k0", reason: .stopped) == [.hide])
        let all = Self.shown(try Self.must())
        _ = all.tick(now: 1.6)
        #expect(all.hideAll() == [.hide] && Self.sent(all.hideAll()).isEmpty)
        #expect(all.answer(.yes, epoch: 1).isEmpty && all.visibility(true, now: 5).isEmpty)  // nothing after
    }
}
