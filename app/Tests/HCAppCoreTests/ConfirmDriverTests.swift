import Foundation
import Testing

@testable import HCAppCore

/// F153 T4c (Rev 2.1 R8), TN1-swift (R13), the driver's wiring through a SessionHost on fakes: the pop-up hides
/// inside the same call on every stop path (the menu's Stop before its stop byte; `confirm_close{stopped}`;
/// `ended`; a gone tree; quit) and sends nothing then; replies go only through `sendConfirm`; submits, typed or
/// spoken, are refused while a card is up.
@MainActor
@Suite struct ConfirmDriverTests {
    final class FakeShell: ConfirmShell {
        let log: Log
        private(set) var shown: [ConfirmCardModel.Card] = []
        init(log: Log) { self.log = log }
        func present(_ card: ConfirmCardModel.Card) {
            shown.append(card)
            log.add("card-present")
        }
        func redraw(_ card: ConfirmCardModel.Card) {}
        func hide() { log.add("card-hide") }
    }

    @MainActor
    final class Pop {
        let rig = Rig()
        let shell: FakeShell
        let driver: ConfirmDriver
        var invalid = 0

        init() {
            shell = FakeShell(log: rig.log)
            let host = rig.host!
            var stop: () -> Void = {}
            driver = ConfirmDriver(
                shell: shell, clock: rig.scheduler, send: { host.sendConfirm($0) }, onInvalid: { stop() })
            let driver = driver
            host.onConfirm = { event in MainActor.assumeIsolated { driver.handle(event) } }
            stop = { [unowned self] in invalid += 1 }
            rig.ready()
        }

        var channel: FakeChannel { rig.launcher.channel }

        func card() throws {
            channel.deliver(.confirmShow(try ConfirmCodecTests.show()))
            driver.visible(true)
            rig.scheduler.advance(ConfirmCardModel.armSeconds)
        }

        var replies: [AppChannelCodec.AppMessage] {
            channel.sent.filter { if case .confirmReply = $0 { true } else { false } }
        }
    }

    @Test func theMenusStopHidesTheCardBeforeTheStopByte() throws {  // T4c, mutant M25
        let pop = Pop()
        try pop.card()
        pop.rig.log.clear()
        pop.rig.host.stop()
        let entries = pop.rig.log.all
        let hide = try #require(entries.firstIndex(of: "card-hide"))
        let byte = try #require(entries.firstIndex(of: "stop-byte"))
        #expect(hide < byte)
        #expect(pop.replies.isEmpty)
    }

    @Test func confirmCloseStoppedHidesInTheSameCall() throws {  // Rev 2.1 R8, mutant M46
        let pop = Pop()
        try pop.card()
        pop.rig.log.clear()
        pop.channel.deliver(.confirmClose(card: "cnf_Z1b2C3d4E5f6G7h8J9k0", reason: .stopped))
        #expect(pop.rig.log.all == ["card-hide"] && !pop.driver.cardUp && pop.replies.isEmpty)
    }

    @Test func endedAndAGoneTreeAndQuitHideToo() throws {
        let ended = Pop()
        try ended.card()
        ended.channel.deliver(.ended(.stopped))
        #expect(!ended.driver.cardUp && ended.rig.log.all.contains("card-hide"))
        let quit = Pop()
        try quit.card()
        quit.rig.quit()
        #expect(!quit.driver.cardUp)
        let gone = Pop()  // the tree's process group goes away with no `ended` (a crash)
        try gone.card()
        gone.rig.log.clear()
        let pid = gone.rig.launcher.lastPid
        gone.rig.group.alive[pid] = false
        gone.rig.launcher.exit(pid, code: 1)
        gone.rig.scheduler.advance(1)
        #expect(!gone.driver.cardUp && gone.rig.log.all.contains("card-hide"))
    }

    @Test func anArmedClickRepliesOnceThroughTheTreesChannel() throws {
        let pop = Pop()
        try pop.card()
        let epoch = try #require(pop.driver.model.armedEpoch)
        pop.driver.clicked(.yes, epoch: epoch)
        pop.driver.clicked(.yes, epoch: epoch)
        #expect(pop.replies == [ConfirmCardModelTests.reply(.yes)])
        #expect(pop.channel.sent.contains(.confirmView(card: "cnf_A1b2C3d4E5f6G7h8J9k0", state: .shown)))
    }

    @Test func theMustExpiryRepliesExpiredOnTheHostsClock() throws {
        let pop = Pop()
        try pop.card()
        pop.rig.scheduler.advance(30)
        #expect(pop.replies == [ConfirmCardModelTests.reply(.expired)])
    }

    @Test func nothingIsSentAfterAStop() throws {
        let pop = Pop()
        try pop.card()
        let epoch = try #require(pop.driver.model.armedEpoch)
        pop.rig.host.stop()
        pop.driver.clicked(.yes, epoch: epoch)
        #expect(pop.replies.isEmpty)
        #expect(!pop.rig.host.sendConfirm(ConfirmCardModelTests.reply(.yes)))
        #expect(!pop.rig.host.sendConfirm(.stop))  // only the pop-up's two messages
    }

    @Test func aSecondCardIsInvalid() throws {
        let pop = Pop()
        try pop.card()
        var body = try ConfirmCodecTests.body("valid/confirm_show_must.json")
        body["card"] = "cnf_B1b2C3d4E5f6G7h8J9k0"
        guard case .confirmShow(let second) = try AppChannelCodec.decode(try ConfirmCodecTests.line(body))
        else {
            throw AppChannelCodec.Invalid(what: "fixture")
        }
        pop.channel.deliver(.confirmShow(second))
        #expect(pop.invalid == 1 && !pop.driver.cardUp)
        #expect(pop.replies == [ConfirmCardModelTests.reply(.cancel)])
    }

    // --- TN1-swift (R13): no typed or spoken "yes" while a card is up -------------------------------------

    @Test func typedAndSpokenSubmitsAreRefusedWhileACardIsUp() {  // mutants M26, M49
        let bar = BarRig()
        var up = true
        bar.model.cardUp = { up }
        bar.ready()
        bar.open()
        bar.type("yes")
        #expect(bar.host.sent.isEmpty && bar.model.notice == AppText.answerCardFirst)
        _ = bar.model.submitVoice("yes")  // a transcript that lands after the card came up
        #expect(bar.host.sent.isEmpty && bar.model.notice == AppText.answerCardFirst)
        up = false
        bar.type("go")
        #expect(bar.host.sent.count == 1)
    }

    @Test func theCardRuleComesFirst() {
        #expect(
            SubmitRule.decide(phase: .ready, pending: nil, cardUp: true) == .refuse(AppText.answerCardFirst))
        #expect(
            SubmitRule.decide(phase: .working(app: "x"), pending: .init(id: "t", sawWork: true), cardUp: true)
                == .refuse(AppText.answerCardFirst))
        #expect(SubmitRule.decide(phase: .ready, pending: nil) == .send)
    }

    // --- security review MEDIUM (F153): a press on card A never answers card B ------------------------------

    @Test func aPressFromTheLastCardNeverAnswersTheNextOne() throws {  // mutant: per-card epoch restored
        let pop = Pop()
        try pop.card()
        let stale = try #require(pop.driver.model.armedEpoch)  // the mouse-down on A's Yes carried this
        pop.channel.deliver(.confirmClose(card: "cnf_A1b2C3d4E5f6G7h8J9k0", reason: .declined))
        var body = try ConfirmCodecTests.body("valid/confirm_show_must.json")
        body["card"] = "cnf_B1b2C3d4E5f6G7h8J9k0"
        body["action_id"] = "act_2"
        body["decision_id"] = "dec_2"
        guard case .confirmShow(let next) = try AppChannelCodec.decode(try ConfirmCodecTests.line(body))
        else {
            throw AppChannelCodec.Invalid(what: "fixture")
        }
        pop.channel.deliver(.confirmShow(next))
        pop.driver.visible(true)
        pop.rig.scheduler.advance(ConfirmCardModel.armSeconds)
        let fresh = try #require(pop.driver.model.armedEpoch)
        #expect(fresh > stale)
        pop.driver.clicked(.yes, epoch: stale)  // the mouse-up, routed to A's detached button
        #expect(pop.replies.isEmpty)
    }

    @Test func epochsNeverRepeatAcrossCards() throws {
        let model = ConfirmCardModel()
        var seen: Set<Int> = []
        for n in 0..<5 {
            _ = model.show(try ConfirmCodecTests.show(), now: Double(n * 10))
            _ = model.visibility(true, now: Double(n * 10) + 1)
            _ = model.tick(now: Double(n * 10) + 2)
            let epoch = try #require(model.armedEpoch)
            #expect(!seen.contains(epoch))
            seen.insert(epoch)
            _ = model.hideAll()
        }
    }
}
