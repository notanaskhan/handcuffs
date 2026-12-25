import Foundation
import Testing

@testable import HCAppCore

/// F102 test steps 1 and 2 (contract § 0.4/§ 0.5, Rev 2 R3/R6/R10/R11a/R13, Rev 3 S2/S7): push-to-talk in the
/// app, on fakes. A press asks the task bar's submit rule, the microphone permission and the target, then
/// sends `listen{start}`; a release sends `listen{end}`; the client's reports drive the indicator; the final
/// transcript is submitted through the bar's one submit path. Nothing here posts input or arms anything.
@Suite struct PTTModelTests {
    typealias Mic = AppChannelCodec.Mic
    typealias Heard = AppChannelCodec.Heard
    static let first = "utt_00000000000000000001"
    static let second = "utt_00000000000000000002"

    final class Rig {
        let bar = BarRig()
        let mic = FakeMic()
        let scheduler = FakeScheduler()
        var ptt: PTTModel!
        var clock = 100.0
        /// Tap to start: how long after the first press `release()` presses again (the second press ends).
        var hold = 3.0

        init(phase: SessionHost.Phase = .ready) {
            ptt = PTTModel(
                bar: bar.model, ids: CountingUtterances(), mic: mic, scheduler: scheduler,
                perform: { [unowned self] in bar.driver.perform($0) })
            ptt.now = { [unowned self] in clock }
            bar.driver.voice = ptt
            bar.model.snapshot(BarRig.snap(phase))
        }

        func press() { bar.driver.perform(ptt.press(captured: bar.workspace.frontmost())) }
        /// The second press (it was the key-up before tap to start).
        func release() {
            clock += hold
            press()
        }
        func mic(
            _ state: AppChannelCodec.MicState, _ id: String = PTTModelTests.first,
            _ reason: AppChannelCodec.MicReason? = nil
        ) {
            bar.driver.perform(ptt.voice(.mic(Mic(id: id, state: state, reason: reason))))
        }
        func heard(_ text: String, final: Bool, _ id: String = PTTModelTests.first) {
            bar.driver.perform(ptt.voice(.heard(Heard(id: id, final: final, text: text))))
        }

        var listens: [AppChannelCodec.AppMessage] {
            bar.host.sent.filter { if case .listen = $0 { return true } else { return false } }
        }
        var tasks: [AppChannelCodec.AppMessage] {
            bar.host.sent.filter { if case .task = $0 { return true } else { return false } }
        }
        /// Tasks and follow-ups, in order.
        var sent: [AppChannelCodec.AppMessage] { TaskStreamTests.sent(self) }
        var view: TaskBarViewModel { bar.view }
    }

    // --- step 1: down / up → start / end ----------------------------------------------------------------------

    @Test func pressSendsStartForTheCapturedAppAndReleaseSendsEnd() {
        let rig = Rig()
        rig.press()
        #expect(rig.listens == [.listen(id: Self.first, op: .start, app: "com.apple.Notes")])
        // Tap to start: the caption is the UI.
        #expect(!rig.bar.presented.contains(.show) && !rig.bar.model.isOpen)
        #expect(rig.ptt.indicator == .opening)
        rig.press()  // auto-repeat: still one start (mutant 3)
        #expect(rig.listens.count == 1)
        rig.release()
        #expect(rig.listens.last == .listen(id: Self.first, op: .end, app: nil))
        rig.release()
        #expect(rig.listens.count == 2)
        #expect(rig.ptt.indicator == .finishing)
    }

    /// Evaluator item 2: the client reports `listening` after the key is already up (its start raced the
    /// release). The app says `end` again (or `cancel`, after a bar close), so the mic never stays open.
    @Test func listeningAfterTheReleaseResendsTheEnd() {
        let rig = Rig()
        rig.press()
        rig.release()
        rig.mic(.listening)
        #expect(
            rig.listens.suffix(2) == [
                .listen(id: Self.first, op: .end, app: nil), .listen(id: Self.first, op: .end, app: nil),
            ])
        #expect(rig.ptt.indicator == .finishing)
        let closed = Rig()
        closed.press()
        // The typed bar, open while listening.
        closed.bar.driver.perform(closed.bar.model.open(captured: nil))
        closed.bar.driver.perform(closed.bar.model.escape())
        closed.mic(.listening)
        #expect(closed.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
    }

    @Test func aSecondPressWithNothingOpenStartsInstead() {
        let rig = Rig()
        rig.release()
        #expect(rig.listens == [.listen(id: Self.first, op: .start, app: "com.apple.Notes")])
    }

    @Test(arguments: [
        // F185: `working` left this list (a press while working opens the mic; PTTReplaceTests).
        (SessionHost.Phase.starting, AppText.starting), (.otherSession, AppText.otherSession),
        (.stopping, AppText.stopping), (.failed(.noBrain), AppText.brainNotRunning),
    ])
    func aPressTheSubmitRuleRefusesOpensNoMic(_ phase: SessionHost.Phase, _ line: String) {  // R10, mutant 8
        let rig = Rig(phase: phase)
        rig.press()
        #expect(rig.bar.host.sent.isEmpty)
        #expect(rig.bar.model.notice == line)
        #expect(rig.ptt.indicator == .off)
    }

    // F185: `aPressWithAPendingTaskSaysSending` is replaced by
    // PTTReplaceTests.pressWhileWorkingOpensTheMicWithTheNotice (a press with a task pending opens the mic).

    @Test func noTargetNoMic() {
        let rig = Rig()
        rig.bar.workspace.front = Apps.us
        rig.press()
        #expect(rig.listens.isEmpty && rig.bar.model.notice == AppText.noTarget)
    }

    // --- the microphone permission (§ 0.6) -------------------------------------------------------------------

    @Test func anUndeterminedMicAsksOnceOnPressAndSendsNothing() {  // mutant 18
        let rig = Rig()
        rig.mic.current = .undetermined
        rig.press()
        #expect(rig.mic.requests == 1 && rig.listens.isEmpty)
        #expect(rig.bar.model.notice == AppText.allowMicrophone)
        rig.release()
        rig.press()
        #expect(rig.mic.requests == 1)  // still pending: no second prompt
        rig.mic.answer(true)
        rig.release()
        rig.press()
        #expect(rig.listens.count == 1)
    }

    @Test func aDeniedMicNeverAsksAndSendsNothing() {
        let rig = Rig()
        rig.mic.current = .denied
        rig.press()
        #expect(rig.mic.requests == 0 && rig.listens.isEmpty)
        #expect(rig.bar.model.notice == AppText.microphoneOff)
        #expect(rig.ptt.indicator == .off)
    }

    // --- step 2: the indicator follows capture ---------------------------------------------------------------

    @Test func theIndicatorFollowsTheClientsReports() {
        let rig = Rig()
        rig.press()
        #expect(rig.ptt.indicator == .opening)
        rig.mic(.listening)
        #expect(rig.ptt.indicator == .listening)
        rig.heard("click", final: false)
        #expect(rig.view.voiceLine == AppText.listening + " " + "click")
        rig.release()
        #expect(rig.ptt.indicator == .finishing)
        rig.mic(.finishing)
        #expect(rig.ptt.indicator == .finishing)
        rig.heard("click Increment", final: true)
        #expect(rig.ptt.indicator == .finishing)  // the final comes before `finished` (Rev 3 S2)
        rig.mic(.finished)
        #expect(rig.ptt.indicator == .off)
        #expect(rig.view.voiceLine == nil)
    }

    @Test func aTerminalForAnotherIDChangesNothing() {  // mutant 5
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.mic(.finished, Self.second)
        rig.heard("not mine", final: true, Self.second)
        #expect(rig.ptt.indicator == .listening && rig.tasks.isEmpty)
    }

    @Test func theTreeEndingTurnsItOff() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.bar.driver.perform(rig.ptt.treeEnded())
        #expect(rig.ptt.indicator == .off && rig.ptt.phase == .idle)
        rig.scheduler.advance(60)
        #expect(rig.listens.count == 1)  // nothing for a gone tree
    }

    @Test func noClockAloneEverTurnsItOff() {  // mutant 4, V5 (random walk)
        var rng = SystemRandomNumberGenerator()
        for _ in 0..<200 {
            let rig = Rig()
            rig.press()
            var terminal = false
            for _ in 0..<10 {
                switch Int.random(in: 0..<6, using: &rng) {
                case 0: rig.mic(.listening)
                case 1: rig.release()
                case 2: rig.mic(.finishing)
                case 3: rig.mic(.maxDuration)
                case 4: rig.scheduler.advance(Double.random(in: 0...50, using: &rng))
                default: rig.heard("x", final: false)
                }
                if rig.ptt.indicator == .off { terminal = true }
            }
            #expect(!terminal, "off without a terminal report or a tree end")
        }
    }

    // --- submitting (§ 0.5, Rev 3 S2) ------------------------------------------------------------------------

    @Test func theFinalIsSubmittedOnceThroughTheBar() {  // V1, mutant 31
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.release()
        rig.heard("click Increment", final: true)
        rig.mic(.finished)
        #expect(
            rig.tasks == [.task(id: "tsk_0000000000000001", text: "click Increment", app: "com.apple.Notes")])
        rig.heard("click Increment", final: true)  // a second final: dropped
        #expect(rig.tasks.count == 1)
        #expect(rig.bar.model.history.entries.first?.text == "click Increment")
    }

    @Test func theTranscriptIsCleanedLikeTypedText() {
        let rig = Rig()
        rig.press()
        rig.release()
        rig.heard("click\u{202E} Increment\n now", final: true)
        #expect(
            rig.tasks == [
                .task(id: "tsk_0000000000000001", text: "click Increment now", app: "com.apple.Notes")
            ])
    }

    @Test(arguments: ["", "   ", "\u{200F}\n"])
    func anEmptyFinalSendsNothing(_ text: String) {  // mutant 9
        let rig = Rig()
        rig.press()
        rig.release()
        rig.heard(text, final: true)
        rig.mic(.finished)
        // Hands-free: an empty final is noise, ignored silently; the second press turned listening off.
        #expect(rig.tasks.isEmpty && rig.bar.model.notice == nil)
        #expect(rig.bar.model.voiceHint?.text == AppText.listeningOff)
    }

    @Test func turningListeningOffWithNothingHeardSaysSo() {
        let rig = Rig()
        rig.press()
        rig.release()
        rig.mic(.cancelled)
        #expect(rig.tasks.isEmpty && rig.bar.model.voiceHint?.text == AppText.listeningOff)
        #expect(rig.ptt.indicator == .off && !rig.ptt.handsFree)
    }

    @Test func aTypedSubmitWhileListeningIsRefused() {  // R11a, mutant 24
        let rig = Rig()
        rig.press()
        rig.bar.type("Add bread")
        #expect(rig.tasks.isEmpty && rig.bar.model.notice == AppText.alreadyListening)
        rig.mic(.listening)
        rig.release()
        rig.mic(.finishing)
        rig.bar.type("Add bread")
        #expect(rig.tasks.isEmpty)
    }

    @Test func theFieldShowsTheCleanedTranscriptThatIsSent() {  // security LOW L1
        let rig = Rig()
        rig.press()
        rig.release()
        rig.bar.model.snapshot(BarRig.snap(.stopping))  // refused: the field keeps it (F185: was `working`)
        rig.heard("click\u{202E} In\u{200B}crement\u{2066}\nnow", final: true)
        #expect(rig.bar.model.field == "click Increment now")
        #expect(rig.bar.model.field == TaskInput.clean("click\u{202E} In\u{200B}crement\u{2066}\nnow"))
        #expect(rig.tasks.isEmpty)
    }

    // F185: `aFinalThatArrivesWhileATaskRunsIsKeptNotSent` (R10) is replaced by
    // PTTReplaceTests.finalWhileWorkingReplaces (a final while a task runs replaces it).

    // --- max_duration and the cap (Rev 2 R3, Rev 3 S7) -------------------------------------------------------

    @Test func afterTheCapTheKeyUpSendsNothingAndTheFinalStillGoesOut() {  // mutant 21
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.mic(.maxDuration)
        #expect(rig.ptt.indicator == .finishing)
        rig.release()
        #expect(rig.listens.count == 1)  // no `end` after the cap
        rig.heard("a long sentence", final: true)
        rig.mic(.finished)
        #expect(rig.tasks.count == 1 && rig.ptt.indicator == .off)
    }

    // --- refusals from the brain or the client ----------------------------------------------------------------

    @Test(arguments: [
        (AppChannelCodec.MicReason.sttNotOnDevice, AppText.voiceNeedsOnDevice),
        (.routingUnavailable, AppText.voiceNeedsRouting), (.noClientVoice, AppText.speechNotReady),
        (.microphoneDenied, AppText.microphoneOff), (.busy, AppText.busy),
        (.sttAssetsNotInstalled, AppText.speechNotReady), (.privateModeInvalid, AppText.privateModeVoiceOff),
    ])
    func aRefusalShowsItsLineAndTurnsTheIndicatorOff(_ reason: AppChannelCodec.MicReason, _ line: String) {
        let rig = Rig()
        rig.press()
        rig.mic(.refused, Self.first, reason)
        #expect(rig.ptt.indicator == .off && rig.bar.model.notice == line)
        #expect(rig.bar.model.isOpen)  // the line is too long for the caption: the bar shows it
        rig.scheduler.advance(60)
        #expect(rig.listens.count == 1)
    }

    /// ADR 0065: a speech refusal shows the menu's download offer when the app has one; others keep their line.
    @Test(arguments: [
        (AppChannelCodec.MicReason.sttAssetsNotInstalled, "offer"), (.sttAssetsDownloading, "offer"),
        (.noClientVoice, "offer"), (.microphoneDenied, AppText.microphoneOff),
        (.sttLocaleUnsupported, AppText.speechNotReady),
    ])
    func aSpeechRefusalShowsTheDownloadHint(_ reason: AppChannelCodec.MicReason, _ line: String) {
        let rig = Rig()
        rig.ptt.speechHint = { "offer" }
        rig.press()
        rig.mic(.refused, Self.first, reason)
        #expect(rig.bar.model.notice == line)
    }

    @Test func everyReasonHasAFixedLine() {
        for reason in AppChannelCodec.MicReason.allCases {
            #expect(!AppText.micRefused(reason).isEmpty, "\(reason)")
        }
    }

    @Test func aRefusedListenSendLeavesNothingOn() {
        let rig = Rig()
        rig.bar.host.acceptListen = false
        rig.press()
        #expect(rig.ptt.indicator == .off && rig.bar.model.notice == AppText.busyRetry)
        #expect(rig.ptt.phase == .idle)
    }

    // --- closing the bar while listening (Rev 2 R13) ----------------------------------------------------------

    @Test func closingTheBarCancelsAndTheFinalIsDropped() {  // mutant 30
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.bar.driver.perform(rig.bar.model.open(captured: nil))  // the typed bar, open while listening
        rig.bar.driver.perform(rig.bar.model.escape())
        #expect(rig.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
        rig.heard("click Increment", final: true)
        rig.mic(.cancelled)
        #expect(rig.tasks.isEmpty)
        // hands-free (human 2026-12-25): the bar is not the switch; listening goes on with a fresh utterance
        #expect(rig.ptt.handsFree && rig.listens.count == 3 && rig.listens.last == Self.start(2))
    }

    // --- ids ---------------------------------------------------------------------------------------------------

    @Test func idsAreFreshPerPressAndValid() {
        let rig = Rig()
        rig.press()
        rig.mic(.refused, Self.first, .busy)
        rig.release()
        rig.press()
        #expect(rig.listens.last == .listen(id: Self.second, op: .start, app: "com.apple.Notes"))
        let random = RandomUtteranceIDs()
        let a = random.next()
        #expect(AppChannelCodec.isUtteranceID(a) && a.count == 24 && a != random.next())
    }
}
