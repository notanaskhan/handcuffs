import Foundation
import Testing

@testable import HCAppCore

/// Tap to start (human 2026-12-22, ADR 0068), on PTTModelTests' rig: one press starts listening at once; releases
/// mean nothing; listening ends at the end of speech, on a second press, on Esc (the client's cancel), after
/// `noSpeechWindow` with no words, or at the cap; the final is submitted once, through the bar's submit path.
extension PTTModelTests {
    typealias Effect = TaskBarModel.Effect
    static let start = AppChannelCodec.AppMessage.listen(id: first, op: .start, app: "com.apple.Notes")
    static let end = AppChannelCodec.AppMessage.listen(id: first, op: .end, app: nil)
    static let cancel = AppChannelCodec.AppMessage.listen(id: first, op: .cancel, app: nil)

    @Test func onePressStartsListeningAtOnceWithTheBarClosed() {
        let rig = Rig()
        rig.press()
        #expect(rig.listens == [Self.start])
        #expect(rig.ptt.indicator == .opening)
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
        #expect(rig.listens == [Self.start])
        rig.clock += 0.1
        rig.press()
        #expect(rig.listens == [Self.start, Self.end])
    }

    @Test func theClientsEndOfSpeechSubmitsTheFinalOnce() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.heard("open notes", final: false)
        rig.mic(.finishing)  // the client's endpoint (trailing quiet): on the wire like an end
        #expect(rig.ptt.indicator == .finishing)
        rig.heard("open notes", final: true)
        rig.heard("open notes again", final: true)
        rig.mic(.finished)
        #expect(rig.tasks == [.task(id: "tsk_0000000000000001", text: "open notes", app: "com.apple.Notes")])
        #expect(rig.listens == [Self.start])  // nothing else was needed from the app
        #expect(rig.ptt.indicator == .off && rig.bar.model.notice == nil && rig.bar.model.voiceHint == nil)
        rig.scheduler.advance(60)
        #expect(rig.listens == [Self.start] && rig.bar.stops == 0)
    }

    @Test func wordsThenQuietEndItFromTheApp() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.scheduler.advance(1)
        rig.heard("add milk", final: false)
        rig.scheduler.advance(PTTModel.quietAfterWords - 0.1)
        rig.heard("add milk to", final: false)  // new words re-arm it
        rig.scheduler.advance(PTTModel.quietAfterWords - 0.1)
        #expect(rig.listens == [Self.start])
        rig.scheduler.advance(0.2)
        #expect(rig.listens == [Self.start, Self.end])
        rig.heard("add milk to the list", final: true)
        rig.mic(.finished)
        #expect(rig.tasks.count == 1)
    }

    @Test func aSecondPressEndsAndAThirdDoesNothing() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.heard("click send", final: false)
        rig.clock += 1
        rig.press()
        #expect(rig.listens == [Self.start, Self.end] && rig.ptt.indicator == .finishing)
        rig.clock += 1
        rig.press()
        #expect(rig.listens.count == 2)
        rig.scheduler.advance(PTTModel.quietAfterWords + 1)
        #expect(rig.listens.count == 2)  // the quiet timer was dropped with the end
        rig.heard("click send", final: true)
        rig.mic(.finished)
        #expect(rig.tasks.count == 1 && rig.ptt.indicator == .off)
    }

    @Test func escCancelsInTheClientAndNothingIsSubmittedOrSaid() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.heard("delete everything", final: false)
        rig.mic(.cancelled)  // the client's stop tap saw Esc and cancelled
        rig.heard("delete everything", final: true)
        #expect(rig.tasks.isEmpty && rig.ptt.indicator == .off)
        #expect(rig.bar.model.notice == nil && rig.bar.model.voiceHint == nil)
        #expect(rig.listens == [Self.start])
    }

    @Test func nothingHeardForFiveSecondsStopsQuietlyWithAHint() {
        let rig = Rig()
        rig.press()
        rig.scheduler.advance(2)  // a cold start: the window counts from `listening`
        rig.mic(.listening)
        rig.scheduler.advance(PTTModel.noSpeechWindow - 0.1)
        #expect(rig.listens == [Self.start])
        rig.heard("", final: false)  // an empty partial is not words
        rig.scheduler.advance(0.2)
        #expect(rig.listens == [Self.start, Self.cancel])
        rig.mic(.cancelled)
        #expect(rig.ptt.indicator == .off && rig.tasks.isEmpty)
        #expect(rig.bar.model.notice == AppText.didNotHear)
        let hint = rig.bar.model.voiceHint
        #expect(hint?.text == "Didn't hear anything.")
        #expect(hint?.until == rig.clock + PTTModel.hintSeconds)
        #expect(!rig.bar.model.isOpen)  // the caption says it; the bar stays closed
        let shown = Caption(mic: .off, heard: nil, hint: hint, now: rig.clock + 1)
        #expect(shown?.text == AppText.didNotHear && shown?.hasWords == false)
        #expect(Caption(mic: .off, heard: nil, hint: hint, now: rig.clock + PTTModel.hintSeconds) == nil)
        rig.scheduler.advance(60)
        #expect(rig.bar.stops == 0)
    }

    @Test func theCapEndsItAndTheFinalIsStillSubmitted() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.heard("a very long request", final: false)
        rig.mic(.maxDuration)
        rig.clock += 1
        rig.press()  // after the cap a press sends nothing
        rig.scheduler.advance(PTTModel.quietAfterWords + 1)
        #expect(rig.listens == [Self.start])
        rig.heard("a very long request", final: true)
        rig.mic(.finished)
        #expect(rig.tasks.count == 1 && rig.ptt.indicator == .off)
    }

    @Test func aRefusalAtThePressOpensTheBarWithItsLine() {
        let rig = Rig()
        rig.mic.current = .denied
        rig.press()
        #expect(rig.listens.isEmpty && rig.bar.model.isOpen)
        #expect(rig.bar.model.notice == AppText.microphoneOff)
    }

    @Test func theMenuSaysPressAndSpeak() {
        let rows = [
            MenuModel.ShortcutRow(title: "⌃⌥V", checked: true, enabled: true),
            MenuModel.ShortcutRow(title: AppText.shortcutNone, checked: false, enabled: true),
        ]
        let menu = MenuModel(.initial, build: "adhoc", pushToTalk: rows)
        #expect(menu.items.contains { $0.title == "Press ⌃⌥V and speak" && !$0.enabled })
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
