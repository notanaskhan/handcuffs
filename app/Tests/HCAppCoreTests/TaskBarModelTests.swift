import Testing

@testable import HCAppCore

/// F180 TaskBarModel on fakes (test steps 1–8; Rev 2 R9/R11/R13). No AppKit, no real workspace, no channel.
@Suite struct TaskBarOpenTests {
    @Test func menuAndHotkeyBothOpenOverTheFrontmostApp() {
        let rig = BarRig()
        rig.open()
        #expect(rig.presented == [.show] && rig.model.target == Apps.notes)
        #expect(rig.workspace.log == ["frontmost"])  // captured before the show effect was performed
        let hot = BarRig(front: Apps.fixture)
        hot.driver.perform(hot.model.hotkey(captured: hot.workspace.frontmost(), isKey: false))
        #expect(hot.presented == [.show] && hot.model.target == Apps.fixture)
    }

    @Test func theFrontmostAppIsUnchangedAfterOpenAndSubmit() {  // the model has no way to activate anything
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("add bread")
        #expect(rig.workspace.front == Apps.notes)
        #expect(!rig.presented.contains { if case .send = $0 { true } else { false } })
    }

    @Test(arguments: [Apps.us, Apps.usReal, Apps.agent, Apps.badID])
    func handcuffsAndNonRegularAppsAreNeverTargets(_ front: TaskApp) {
        let rig = BarRig(front: front, apps: [Apps.notes, Apps.us, Apps.usReal, Apps.agent, Apps.badID])
        rig.ready()
        rig.open()
        #expect(rig.model.target == nil)
        #expect(rig.model.targets == [Apps.notes])
        #expect(rig.view.reason == AppText.noTarget && !rig.view.submitEnabled)
        rig.type("add bread")
        #expect(rig.host.sent.isEmpty && rig.model.notice == AppText.noTarget)
    }

    @Test func noFrontmostAppDisablesSubmitWithTheFixedReason() {
        let rig = BarRig(front: nil)
        rig.ready()
        rig.open()
        #expect(!rig.view.submitEnabled && rig.view.reason == AppText.noTarget)
    }

    @Test func anotherTargetCanBeChosen() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        let index = rig.model.targets.firstIndex(of: Apps.fixture)!
        rig.driver.handle(.chooseTarget(index))
        rig.type("click Increment")
        #expect(
            rig.host.sent == [
                .task(id: "tsk_0000000000000001", text: "click Increment", app: Apps.fixture.bundleID)
            ])
    }

    @Test func staleListPointsAtSelf() {  // M39
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.model.targets = [Apps.usReal]  // built before that pid became ours
        rig.driver.handle(.chooseTarget(0))
        rig.type("add bread")
        #expect(rig.host.sent.isEmpty && rig.model.notice == AppText.noTarget)
    }

    @Test func staleListDeadApp() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.workspace.dead = [Apps.notes.pid]
        rig.type("add bread")
        #expect(rig.host.sent.isEmpty && rig.model.notice == AppText.targetGone)
    }

    @Test func indexOutOfRange() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.driver.handle(.chooseTarget(99))
        rig.type("add bread")
        #expect(rig.host.sent.isEmpty && rig.model.notice == AppText.noTarget)
    }

    @Test func hotkeyWhileOpenRefocuses() {
        let rig = BarRig()
        rig.open()
        #expect(rig.model.hotkey(captured: Apps.fixture, isKey: false) == [.focus])
    }

    @Test func hotkeyWhileKeyCloses() {
        let rig = BarRig()
        rig.open()
        #expect(rig.model.hotkey(captured: Apps.fixture, isKey: true) == [.hide] && !rig.model.isOpen)
    }

    @Test func noRecaptureWhileOpen() {
        let rig = BarRig()
        rig.open()
        _ = rig.model.hotkey(captured: Apps.fixture, isKey: false)
        _ = rig.model.open(captured: Apps.fixture)
        #expect(rig.model.target == Apps.notes)
    }
}

@Suite struct TaskBarSubmitTests {
    @Test func oneCleanTaskAndNothingElse() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("  add\u{202E} bread\n\n to\tthe list  ")
        #expect(
            rig.host.sent == [
                .task(id: "tsk_0000000000000001", text: "add bread to the list", app: "com.apple.Notes")
            ])
        #expect(rig.model.field.isEmpty && rig.stops == 0)
    }

    @Test(arguments: ["", "   ", "\n\t", "\u{202E}\u{200F}"])
    func emptyOrWhitespaceSendsNothing(_ text: String) {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type(text)
        #expect(rig.host.sent.isEmpty && rig.model.pending == nil && rig.model.notice == nil)
    }

    @Test func tooLongIsRefusedWithFixedText() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type(String(repeating: "\u{1F600}", count: 2001))
        #expect(rig.host.sent.isEmpty && rig.model.notice == AppText.tooLong)
        rig.type(String(repeating: "\u{1F600}", count: 2000))
        #expect(rig.host.sent.count == 1)
    }

    @Test func doubleSubmitSendsOne() {  // M7; F185: the field is cleared, so the second Enter sends nothing
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("one")
        rig.driver.handle(.submit)
        #expect(rig.host.sent.count == 1 && rig.model.replacing.isEmpty)
    }

    @Test func readyReenablesOnlyAfterTheResult() {  // M8; F185: while a task is pending the bar replaces it
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("one")
        rig.model.snapshot(BarRig.snap(.working(app: "Notes")))
        #expect(rig.view.reason == AppText.replaceHint && rig.view.submitTitle == AppText.stopAndSend)
        rig.model.snapshot(BarRig.snap(.ready))
        #expect(rig.view.submitEnabled && rig.view.submitTitle == AppText.stopAndSend)
        rig.model.task(result("tsk_0000000000000001", .done))
        #expect(rig.view.submitEnabled && rig.view.submitTitle == AppText.submit && rig.view.reason == nil)
    }

    @Test func readyWithoutResultOffersToReplace() {  // F185: was "points to Stop" (waitingForLast)
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("one")
        rig.model.snapshot(BarRig.snap(.working(app: "Notes")))
        rig.model.snapshot(BarRig.snap(.ready))
        #expect(rig.view.reason == AppText.replaceHint && rig.model.decision == .replace)
    }

    @Test func aRefusedSendClearsPendingWithAFixedNotice() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.host.accept = false
        rig.type("one")
        #expect(rig.model.pending == nil && rig.model.notice == AppText.busyRetry)
        rig.host.accept = true
        rig.type("one")
        #expect(rig.host.sent.count == 1)
    }

    @Test(arguments: [  // F185: `working` left this list (a task while working is sent; the brain replaces)
        SessionHost.Phase.starting, .stopping, .failed(.noBrain), .otherSession, .quitting,
    ])
    func busyPhasesQueueNothing(_ phase: SessionHost.Phase) {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(phase))
        rig.open()
        rig.type("one")
        #expect(rig.host.sent.isEmpty && rig.model.pending == nil && !rig.view.submitEnabled)
        rig.ready()
        rig.type("one")
        #expect(rig.host.sent.count == 1)
    }
}

@Suite struct TaskBarBrainTests {
    static func running() -> BarRig {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("add bread")
        return rig
    }

    @Test func progressThenResultInOrder() {
        let rig = Self.running()
        rig.model.task(progress("tsk_0000000000000001", step: 1))
        rig.model.task(progress("tsk_0000000000000001", step: 2, kind: .wouldAsk, label: "Send"))
        rig.model.task(result("tsk_0000000000000001", .cancelled, .confirmUnavailable, planned: 2))
        #expect(
            rig.model.lines == [
                "1. Would click \"Add\"", "2. Would ask you before: click \"Send\"", AppText.cancelledConfirm,
            ])
        #expect(rig.model.pending == nil)
    }

    @Test func linesForAnotherTaskAreIgnored() {  // M28
        let rig = Self.running()
        rig.model.task(progress("tsk_9999999999999999", step: 1))
        rig.model.task(result("tsk_9999999999999999", .done))
        #expect(rig.model.lines.isEmpty && rig.model.pending != nil)
    }

    @Test func treeEndedWithAStopSaysStopped() {
        let rig = Self.running()
        rig.model.task(.treeEnded(.stopped, stopIssued: false))
        #expect(rig.model.lines == [AppText.stopped] && rig.model.pending == nil)
        let issued = Self.running()
        issued.model.task(.treeEnded(.error, stopIssued: true))
        #expect(issued.model.lines == [AppText.stopped])
    }

    @Test(arguments: [AppChannelCodec.EndReason.error, .peerLost, .quit])
    func treeEndedOtherwiseSaysEndedNeverPlanned(_ reason: AppChannelCodec.EndReason) {  // M9
        let rig = Self.running()
        rig.model.task(progress("tsk_0000000000000001", step: 1))
        rig.model.task(.treeEnded(reason, stopIssued: false))
        #expect(rig.model.lines.last == AppText.endedEarly)
        #expect(!rig.model.lines.contains { $0.hasPrefix("Planned") || $0.contains("Done") })
    }

    @Test func treeEndedWithoutAReasonSaysEnded() {
        let rig = Self.running()
        rig.model.task(.treeEnded(nil, stopIssued: false))
        #expect(rig.model.lines == [AppText.endedEarly])
    }

    @Test func treeEndedClearsPendingAndTheNextReadyReenables() {  // M33
        let rig = Self.running()
        rig.model.snapshot(BarRig.snap(.stopping))
        rig.model.task(.treeEnded(.stopped, stopIssued: true))
        rig.model.snapshot(BarRig.snap(.starting))
        #expect(!rig.view.submitEnabled)
        rig.ready()
        #expect(rig.view.submitEnabled)
    }

    @Test func treeEndedWithNothingPendingAddsNothing() {
        let rig = BarRig()
        rig.model.task(.treeEnded(.stopped, stopIssued: true))
        #expect(rig.model.lines.isEmpty)
    }
}

@Suite struct TaskBarEscapeAndStopTests {
    @Test func escapeOnlyCloses() {  // M20
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.model.edit("half typed")
        rig.driver.perform(rig.model.escape())
        #expect(rig.presented == [.show, .hide] && !rig.model.isOpen)
        #expect(rig.host.sent.isEmpty && rig.stops == 0 && rig.model.field == "half typed")
        #expect(rig.model.escape().isEmpty)  // already closed: nothing
    }

    @Test func barStopIsTheStopRoute() {  // M19: the closure the menu's Stop uses (AppDelegate passes one)
        let rig = BarRig()
        rig.driver.handle(.stop)
        #expect(rig.stops == 1 && rig.host.sent.isEmpty)
        rig.ready()
        rig.open()
        rig.type("one")
        rig.driver.handle(.stop)
        #expect(rig.stops == 2 && rig.host.sent.count == 1)
    }

    @Test func closeSendsNothing() {
        let rig = BarRig()
        rig.open()
        rig.driver.handle(.close)
        #expect(rig.presented == [.show, .hide] && rig.host.sent.isEmpty)
    }
}
