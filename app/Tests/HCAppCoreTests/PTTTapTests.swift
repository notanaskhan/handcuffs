import Foundation
import Testing

@testable import HCAppCore

/// Hands-free listening (human 2026-12-23, ADR 0068 amendments), on PTTModelTests' rig: one press turns listening
/// on; each utterance the client ends on a pause is classified and auto-sent, then the next utterance starts; a
/// second press or "stop listening" turns it off; "stop" alone reaches the menu's Stop while a task runs; Esc
/// cancels only the utterance in progress; filler and single words are ignored. Releases mean nothing.
extension PTTModelTests {
    typealias Effect = TaskBarModel.Effect
    static let start = AppChannelCodec.AppMessage.listen(id: first, op: .start, app: "com.apple.Notes")
    static let end = AppChannelCodec.AppMessage.listen(id: first, op: .end, app: nil)
    static let cancel = AppChannelCodec.AppMessage.listen(id: first, op: .cancel, app: nil)

    static func utt(_ n: Int) -> String {
        let digits = String(n)
        return "utt_" + String(repeating: "0", count: 20 - digits.count) + digits
    }
    static func start(_ n: Int, app: String = "com.apple.Notes") -> AppChannelCodec.AppMessage {
        .listen(id: utt(n), op: .start, app: app)
    }
    static func follow(_ n: Int, _ text: String, follows: Int, app: String = "com.apple.Notes")
        -> AppChannelCodec.AppMessage
    {
        .followUp(id: TaskStreamTests.id(n), text: text, app: app, follows: TaskStreamTests.id(follows))
    }
    static func task(_ n: Int, _ text: String, app: String = "com.apple.Notes") -> AppChannelCodec.AppMessage
    {
        let digits = String(n)
        return .task(
            id: "tsk_" + String(repeating: "0", count: 16 - digits.count) + digits, text: text, app: app)
    }

    /// One whole utterance n: listening, a partial, the client's pause endpoint, the final, finished.
    static func say(_ rig: Rig, _ n: Int, _ text: String) {
        rig.mic(.listening, utt(n))
        rig.heard(text, final: false, utt(n))
        rig.mic(.finishing, utt(n))
        rig.heard(text, final: true, utt(n))
        rig.mic(.finished, utt(n))
    }

    @Test func onePressStartsListeningAtOnceWithTheBarClosed() {
        let rig = Rig()
        rig.press()
        #expect(rig.listens == [Self.start])
        #expect(rig.ptt.indicator == .opening && rig.ptt.handsFree)
        #expect(!rig.bar.model.isOpen && rig.bar.presented.isEmpty)
        rig.mic(.listening)
        rig.heard("open no", final: false)
        #expect(rig.ptt.indicator == .listening && rig.bar.model.heard == "open no")
        #expect(Caption(mic: rig.bar.model.voice, heard: rig.bar.model.heard)?.text == "open no")
    }

    @Test func keyReleasesAreNotRoutedAnyMore() {
        let sig = HotkeyDispatch.signature
        #expect(
            HotkeyDispatch.route(signature: sig, id: HotkeyRole.pushToTalk.carbonID, kind: .released) == nil)
        #expect(
            HotkeyDispatch.route(signature: sig, id: HotkeyRole.pushToTalk.carbonID, kind: .pressed)
                == .press(.pushToTalk))
    }

    @Test func anAutoRepeatPressRightAfterTheStartIsTheSamePress() {
        let rig = Rig()
        rig.press()
        rig.clock += PTTModel.repeatGap - 0.05
        rig.press()
        #expect(rig.listens == [Self.start] && rig.ptt.handsFree)
        rig.clock += 0.1
        rig.press()
        #expect(rig.listens == [Self.start, Self.end] && !rig.ptt.handsFree)
    }

    @Test func onePressSendsManyCommandsEachOnItsPause() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open notes")
        #expect(rig.tasks == [Self.task(1, "open notes")])
        #expect(rig.listens == [Self.start(1), Self.start(2)])  // straight on to the next utterance
        #expect(rig.ptt.indicator == .opening && rig.bar.model.heard == nil)  // the caption cleared
        rig.clock += 5
        // A task is still running: everything said joins it (no wake word, ADR 0068 amendment 2026-12-24).
        Self.say(rig, 2, "Housefly, add milk to the list")
        rig.clock += 5
        Self.say(rig, 3, "now play some music")
        #expect(rig.tasks.count == 1 && rig.sent.last == Self.follow(3, "now play some music", follows: 1))
        #expect(rig.listens.last == Self.start(4) && rig.ptt.handsFree)
        #expect(rig.bar.model.notice == nil && rig.bar.stops == 0)
    }

    /// No time limit (general-agent.md § 6): a long silence never turns listening off.
    @Test func listeningNeverTurnsItselfOff() {
        let rig = Rig()
        rig.press()
        rig.clock += 3600
        rig.mic(.listening, Self.utt(1))
        rig.heard("", final: true, Self.utt(1))  // the utterance ends with nothing said
        rig.mic(.finished, Self.utt(1))
        #expect(rig.ptt.handsFree && rig.listens == [Self.start(1), Self.start(2)])
        #expect(rig.ptt.indicator != .off)
    }

    /// Human 2026-12-23: one press, then just talk — the app ends the utterance once its words stop changing,
    /// even when the client's silence end never fires (fillers, room sound).
    @Test func wordsThatStopChangingEndTheUtteranceWithNoSecondPress() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening, Self.utt(1))
        rig.heard("uh can you open", final: false, Self.utt(1))
        rig.clock += 1
        rig.heard("uh can you open notes", final: false, Self.utt(1))
        #expect(rig.listens == [Self.start(1)])  // still talking
        rig.scheduler.advance(PTTModel.settleSeconds)  // the words stayed the same
        #expect(rig.listens == [Self.start(1), .listen(id: Self.utt(1), op: .end, app: nil)])
        rig.heard("uh can you open notes", final: true, Self.utt(1))
        rig.mic(.finished, Self.utt(1))
        #expect(rig.tasks.count == 1 && rig.ptt.handsFree && rig.listens.last == Self.start(2))
    }

    @Test func anUnfinishedSentenceWaitsLonger() {
        #expect(PTTModel.unfinished("open notes and"))
        #expect(PTTModel.unfinished("open notes,"))
        #expect(!PTTModel.unfinished("open notes"))
        let rig = Rig()
        rig.press()
        rig.mic(.listening, Self.utt(1))
        rig.heard("open notes and", final: false, Self.utt(1))
        rig.scheduler.advance(PTTModel.settleSeconds)
        #expect(rig.listens == [Self.start(1)])  // not yet: the sentence isn't finished
        rig.scheduler.advance(PTTModel.unfinishedSettleSeconds - PTTModel.settleSeconds)
        #expect(rig.listens.last == .listen(id: Self.utt(1), op: .end, app: nil))
    }

    @Test func eachCommandTargetsTheFrontmostAppWhenItEnds() {
        let rig = Rig()
        rig.bar.workspace.apps.append(Apps.safari)
        rig.press()
        Self.say(rig, 1, "open safari please")
        rig.bar.workspace.front = Apps.safari
        rig.clock += 3
        Self.say(rig, 2, "Housefly, search for cats")
        #expect(rig.sent.last == Self.follow(2, "search for cats", follows: 1, app: "com.apple.Safari"))
        rig.bar.workspace.front = Apps.us  // handcuffs itself is never a target: the last one is kept
        rig.clock += 3
        Self.say(rig, 3, "Housefly, scroll down a bit")
        #expect(rig.sent.last == Self.follow(3, "scroll down a bit", follows: 1, app: "com.apple.Safari"))
    }

    /// No wake word (ADR 0068 amendment 2026-12-24): speech without the name while a task runs joins it, long
    /// after the last command too (no 3 s gap); nothing is replaced and listening goes on.
    @Test func whileATaskRunsAnySpeechJoinsIt() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open notes")
        rig.clock += 30
        Self.say(rig, 2, "and then the weather tomorrow")
        #expect(rig.tasks.count == 1 && rig.ptt.handsFree && rig.bar.stops == 0)
        #expect(rig.sent.last == Self.follow(2, "and then the weather tomorrow", follows: 1))
        #expect(rig.bar.model.replacing.isEmpty && rig.listens.last == Self.start(3))
    }

    @Test func aSecondPressTurnsListeningOffAndSendsWhatWasHeard() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open notes")
        rig.clock += 3
        rig.mic(.listening, Self.utt(2))
        rig.heard("Housefly, add eggs", final: false, Self.utt(2))
        rig.press()
        #expect(!rig.ptt.handsFree && rig.listens.last == .listen(id: Self.utt(2), op: .end, app: nil))
        rig.heard("Housefly, add eggs", final: true, Self.utt(2))
        rig.mic(.finished, Self.utt(2))
        #expect(rig.sent.count == 2 && rig.listens.count == 3)  // no new utterance after the last one
        #expect(rig.ptt.indicator == .off && rig.bar.model.voiceHint?.text == AppText.listeningOff)
        rig.press()  // a third press starts listening again
        #expect(rig.ptt.handsFree && rig.listens.last == Self.start(3))
    }

    @Test func sayingStopListeningTurnsItOffAndSendsNothing() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "Stop listening.")
        #expect(rig.tasks.isEmpty && !rig.ptt.handsFree && rig.listens == [Self.start])
        #expect(rig.ptt.indicator == .off && rig.bar.model.voiceHint?.text == AppText.listeningOff)
        #expect(rig.bar.stops == 0)
    }

    @Test func sayingStopWhileATaskRunsUsesTheMenusStop() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open notes")
        rig.bar.model.snapshot(BarRig.snap(.working(app: "Notes")))
        rig.clock += 3
        rig.mic(.listening, Self.utt(2))
        rig.mic(.finishing, Self.utt(2))
        rig.heard("Stop!", final: true, Self.utt(2))
        #expect(rig.bar.stops == 1 && rig.tasks.count == 1)
        #expect(!rig.ptt.handsFree)  // Stop ends the tree, and the mic with it
        rig.mic(.finished, Self.utt(2))
        #expect(rig.listens.count == 2)  // nothing reopens the mic after a Stop
        _ = rig.ptt.treeEnded()
        #expect(rig.ptt.indicator == .off)
    }

    @Test(arguments: ["cancel", "Cancel.", "um stop"])
    func stopWordsAloneStopAndLongerPhrasesAreTasks(_ said: String) {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open notes")
        rig.clock += 3
        Self.say(rig, 2, said)
        #expect(rig.bar.stops == 1 && rig.tasks.count == 1)
        let other = Rig()
        other.press()
        Self.say(other, 1, "open notes")
        other.clock += 3
        Self.say(other, 2, "Housefly, stop the music")
        #expect(other.bar.stops == 0 && other.sent.last == Self.follow(2, "stop the music", follows: 1))
    }

    @Test func stopWithNothingRunningSaysSoAndKeepsListening() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "stop")
        #expect(rig.bar.stops == 0 && rig.tasks.isEmpty && rig.ptt.handsFree)
        #expect(rig.bar.model.voiceHint?.text == AppText.nothingToStop)
        #expect(rig.listens.last == Self.start(2))
        rig.mic(.listening, Self.utt(2))
        let shown = Caption(
            mic: rig.bar.model.voice, heard: nil, hint: rig.bar.model.voiceHint, now: rig.clock + 1,
            key: "⌃⌥V")
        #expect(shown?.text == AppText.nothingToStop && shown?.prompt == AppText.listeningPrompt(key: "⌃⌥V"))
    }

    @Test(arguments: ["", "   ", "um", "uh, hmm.", "Notes", "\u{202E}\u{200B} ok"])
    func noiseAndSingleWordsAreIgnored(_ said: String) {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, said)
        #expect(rig.tasks.isEmpty && rig.bar.stops == 0 && rig.ptt.handsFree)
        #expect(rig.listens.last == Self.start(2) && rig.bar.model.notice == nil)
    }

    @Test func controlAndBidiCharactersAreStrippedBeforeSubmit() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open\u{202E} notes\u{0007}")
        #expect(rig.tasks == [Self.task(1, "open notes")])
    }

    @Test func escCancelsOnlyTheUtteranceAndListeningGoesOn() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.heard("delete everything", final: false)
        rig.clock += 2
        rig.mic(.cancelled)  // the client's stop tap saw Esc and cancelled
        rig.heard("delete everything", final: true)
        #expect(rig.tasks.isEmpty && rig.ptt.handsFree)
        #expect(rig.bar.model.notice == nil && rig.bar.model.voiceHint == nil)
        #expect(rig.listens == [Self.start, Self.start(2)])
        rig.clock += 2
        Self.say(rig, 2, "open notes")
        #expect(rig.tasks == [Self.task(1, "open notes")])
    }

    @Test func utterancesThatEndAtOnceWithNothingHeardStopTheLoop() {
        let rig = Rig()
        rig.press()
        for n in 1...PTTModel.maxQuickEnds { rig.mic(.cancelled, Self.utt(n)) }
        #expect(!rig.ptt.handsFree && rig.ptt.indicator == .off)
        #expect(rig.listens.count == PTTModel.maxQuickEnds)
        #expect(rig.bar.model.voiceHint?.text == AppText.voiceFailed)
    }

    @Test func silenceIsNormalWhileListening() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.scheduler.advance(100)
        #expect(rig.listens == [Self.start] && rig.ptt.indicator == .listening)
        rig.clock += 120
        rig.mic(.maxDuration)  // the 2-minute cap with nothing heard
        rig.heard("", final: true)
        rig.mic(.finished)
        #expect(rig.tasks.isEmpty && rig.bar.model.voiceHint == nil && rig.ptt.handsFree)
        #expect(rig.listens == [Self.start, Self.start(2)])
    }

    @Test func aStoppedRefusalTurnsListeningOffAndAMicFailureIsRetried() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open notes")
        rig.mic(.refused, Self.utt(2), .stopped)
        #expect(!rig.ptt.handsFree && rig.listens.count == 2 && rig.bar.model.isOpen)
        let failed = Rig()
        failed.press()
        failed.mic(.listening)
        failed.mic(.audioFailed)  // human 2026-12-25: a failure never turns listening off by itself
        #expect(failed.ptt.handsFree && failed.listens.last == Self.start(2))
    }

    @Test func theListeningStartIsKeptForTheCountdownAndClearedAtTheEnd() {
        let rig = Rig()
        rig.press()
        #expect(rig.bar.model.voiceSince == nil)
        rig.clock += 0.5
        rig.mic(.listening)
        #expect(rig.bar.model.voiceSince == 100.5)
        rig.mic(.maxDuration)
        rig.heard("book a table", final: true)
        rig.mic(.finished)
        #expect(rig.bar.model.voiceSince == nil && rig.tasks.count == 1)
    }

    /// No window opens after speech (general-agent.md § 9): the caption says it was too long; the field keeps it.
    @Test func aFinalTooLongToSendSaysSoInTheCaptionAndOpensNothing() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        let long = String(repeating: "word ", count: 500)  // 2500 scalars, over the task limit
        rig.mic(.maxDuration)
        rig.heard(long, final: true)
        #expect(rig.tasks.isEmpty)
        #expect(!rig.bar.model.isOpen && rig.bar.presented.isEmpty && rig.bar.model.notice == AppText.tooLong)
        #expect(rig.bar.model.voiceHint?.text == AppText.tooLong)
        #expect(rig.bar.model.field == TaskInput.clean(long))
    }

    @Test func theCapEndsTheUtteranceAndTheFinalIsStillSubmitted() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.heard("a very long request", final: false)
        rig.mic(.maxDuration)
        rig.heard("a very long request", final: true)
        rig.mic(.finished)
        #expect(rig.tasks.count == 1 && rig.listens.last == Self.start(2))
    }

    @Test func aSubmitTheRuleRefusesSaysWhyInTheCaption() {
        let rig = Rig()
        rig.bar.model.cardUp = { true }
        rig.press()  // a card up refuses the first press (the bar opens with its line)
        #expect(rig.listens.isEmpty && !rig.ptt.handsFree)
        let later = Rig()
        later.press()
        later.bar.model.cardUp = { true }  // a card comes up while listening
        Self.say(later, 1, "click the button")
        #expect(later.tasks.isEmpty && later.bar.model.voiceHint?.text == AppText.answerCardFirst)
        #expect(later.ptt.handsFree)
    }

    @Test func aTypedSubmitIsRefusedWhileHandsFreeIsOn() {
        let rig = Rig()
        rig.press()
        Self.say(rig, 1, "open notes")
        #expect(rig.bar.model.voiceActive())
        rig.clock += 3
        rig.press()
        rig.mic(.cancelled, Self.utt(2))
        #expect(!rig.bar.model.voiceActive())
    }

    @Test func aRefusalAtThePressOpensTheBarWithItsLine() {
        let rig = Rig()
        rig.mic.current = .denied
        rig.press()
        #expect(rig.listens.isEmpty && rig.bar.model.isOpen && !rig.ptt.handsFree)
        #expect(rig.bar.model.notice == AppText.microphoneOff)
    }

    @Test func theMenuSaysHowHandsFreeWorks() {
        let rows = [
            MenuModel.ShortcutRow(title: "⌃⌥V", checked: true, enabled: true),
            MenuModel.ShortcutRow(title: AppText.shortcutNone, checked: false, enabled: true),
        ]
        let menu = MenuModel(.initial, build: "adhoc", pushToTalk: rows)
        let help =
            "Press ⌃⌥V to start listening; just talk — \(AppText.defaultAgent) acts when you pause. "
            + "Press again to stop listening."
        #expect(menu.items.contains { $0.title == help && !$0.enabled })
        #expect(menu.items.contains { $0.title == "Voice key" })
        let off = [
            MenuModel.ShortcutRow(title: "⌃⌥V", checked: false, enabled: true),
            MenuModel.ShortcutRow(title: AppText.shortcutNone, checked: true, enabled: true),
        ]
        #expect(
            !MenuModel(.initial, build: "adhoc", pushToTalk: off).items.contains {
                $0.title.hasPrefix("Press ")
            })
        #expect(AppText.allowMicrophone.contains("press the key again"))
    }
}
