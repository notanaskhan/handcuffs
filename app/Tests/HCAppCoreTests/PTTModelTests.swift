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

        init(phase: SessionHost.Phase = .ready) {
            ptt = PTTModel(
                bar: bar.model, ids: CountingUtterances(), mic: mic, scheduler: scheduler,
                perform: { [unowned self] in bar.driver.perform($0) })
            bar.driver.voice = ptt
            bar.model.snapshot(BarRig.snap(phase))
        }

        func press() { bar.driver.perform(ptt.press(captured: bar.workspace.frontmost())) }
        func release() { bar.driver.perform(ptt.release()) }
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
        var view: TaskBarViewModel { bar.view }
    }

    // --- step 1: down / up → start / end ----------------------------------------------------------------------

    @Test func pressSendsStartForTheCapturedAppAndReleaseSendsEnd() {
        let rig = Rig()
        rig.press()
        #expect(rig.listens == [.listen(id: Self.first, op: .start, app: "com.apple.Notes")])
        #expect(rig.bar.presented.contains(.show))  // the bar shows the voice line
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
        closed.bar.driver.perform(closed.bar.model.escape())
        closed.mic(.listening)
        #expect(closed.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
    }

    @Test func aReleaseWithNoPressDoesNothing() {
        let rig = Rig()
        rig.release()
        #expect(rig.bar.host.sent.isEmpty)
    }

    @Test(arguments: [
        (SessionHost.Phase.starting, AppText.starting), (.working(app: "Notes"), AppText.busy),
        (.stopping, AppText.stopping), (.failed(.noBrain), AppText.brainNotRunning),
    ])
    func aPressTheSubmitRuleRefusesOpensNoMic(_ phase: SessionHost.Phase, _ line: String) {  // R10, mutant 8
        let rig = Rig(phase: phase)
        rig.press()
        #expect(rig.bar.host.sent.isEmpty)
        #expect(rig.bar.model.notice == line)
        #expect(rig.ptt.indicator == .off)
    }

    @Test func aPressWithAPendingTaskSaysSending() {
        let rig = Rig()
        rig.bar.open()
        rig.bar.type("Add bread")
        rig.press()
        #expect(rig.listens.isEmpty && rig.bar.model.notice == AppText.sending)
    }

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
        rig.release()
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
        #expect(rig.tasks.isEmpty && rig.bar.model.notice == AppText.didNotCatch)
    }

    @Test func finishedWithoutAFinalSaysDidntCatchThat() {
        let rig = Rig()
        rig.press()
        rig.release()
        rig.mic(.cancelled)
        #expect(rig.tasks.isEmpty && rig.bar.model.notice == AppText.didNotCatch)
        #expect(rig.ptt.indicator == .off)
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
        rig.bar.model.snapshot(BarRig.snap(.working(app: "Notes")))  // refused: the field keeps it
        rig.heard("click\u{202E} In\u{200B}crement\u{2066}\nnow", final: true)
        #expect(rig.bar.model.field == "click Increment now")
        #expect(rig.bar.model.field == TaskInput.clean("click\u{202E} In\u{200B}crement\u{2066}\nnow"))
        #expect(rig.tasks.isEmpty)
    }

    @Test func aFinalThatArrivesWhileATaskRunsIsKeptNotSent() {  // R10
        let rig = Rig()
        rig.press()
        rig.release()
        rig.bar.model.snapshot(BarRig.snap(.working(app: "Notes")))
        rig.heard("click Increment", final: true)
        #expect(rig.tasks.isEmpty)
        #expect(rig.bar.model.notice == AppText.busy && rig.bar.model.field == "click Increment")
    }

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
        rig.release()
        #expect(rig.listens.count == 1)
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
        rig.bar.driver.perform(rig.bar.model.escape())
        #expect(rig.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
        rig.release()
        #expect(rig.listens.count == 2)  // no `end` after the cancel
        rig.heard("click Increment", final: true)
        rig.mic(.cancelled)
        #expect(rig.tasks.isEmpty && rig.ptt.indicator == .off)
    }

    // --- the watchdog (Rev 2 R6) ------------------------------------------------------------------------------

    @Test func silenceAfterThePressCancelsThenStops() {
        let rig = Rig()
        rig.press()
        rig.scheduler.advance(PTTWatchdog.startWindow - 0.1)
        #expect(rig.listens.count == 1)
        rig.scheduler.advance(0.2)
        #expect(rig.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
        rig.scheduler.advance(PTTWatchdog.cancelGrace + 0.1)
        #expect(rig.bar.stops == 1)  // the menu's Stop route (mutant 6)
        #expect(rig.ptt.indicator != .off)  // off only once the tree is gone
        rig.bar.driver.perform(rig.ptt.treeEnded())
        #expect(rig.ptt.indicator == .off)
    }

    @Test func theWindowFollowsTheLastClientReport() {  // mutant 27
        let rig = Rig()
        rig.press()
        rig.scheduler.advance(2)
        rig.mic(.listening)
        rig.scheduler.advance(32)
        rig.release()
        rig.mic(.finishing)
        rig.scheduler.advance(1)
        rig.heard("long", final: true)
        rig.mic(.finished)
        rig.scheduler.advance(60)
        #expect(!rig.listens.contains(.listen(id: Self.first, op: .cancel, app: nil)) && rig.bar.stops == 0)
    }

    @Test func silenceWhileListeningCancelsAfterTheListeningWindow() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.scheduler.advance(PTTWatchdog.listeningWindow - 0.1)
        #expect(rig.listens.count == 1)
        rig.scheduler.advance(0.2)
        #expect(rig.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
        rig.mic(.cancelled)
        rig.scheduler.advance(10)
        #expect(rig.bar.stops == 0)
    }

    @Test func silenceWhileFinishingCancelsAfterTheFinishingWindow() {
        let rig = Rig()
        rig.press()
        rig.mic(.listening)
        rig.release()
        rig.mic(.finishing)
        rig.scheduler.advance(PTTWatchdog.finishingWindow + 0.1)
        #expect(rig.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
    }

    @Test func theWindowsAreTheContractsNumbers() {
        #expect(PTTWatchdog.startWindow == 10 && PTTWatchdog.listeningWindow == 36.5)
        #expect(PTTWatchdog.finishingWindow == 4.5 && PTTWatchdog.cancelGrace == 2)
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
