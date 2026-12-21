import Testing

@testable import HCAppCore

/// F120 (contract § 0.3 as replaced by Rev 1 E1; S5, S5b, S5c, S6; mutants M10/M15): the task bar never holds key
/// focus while Live is acting. A Live submit hides the bar; while Live+working the hotkey and the menu show it
/// passive (never key); a key bar is closed when Live+working starts. Live progress kinds have their own lines.
@Suite struct TaskBarLiveTests {
    @Test func keyIsAllowedExceptWhileLiveIsActing() {
        let rig = BarRig()
        let cases: [(SessionHost.Phase, Mode, Bool)] = [
            (.ready, .rehearsal, true), (.working(app: "Notes"), .rehearsal, true), (.ready, .live, true),
            (.working(app: "Notes"), .live, false), (.starting, .live, true),
        ]
        for (phase, mode, allowed) in cases {
            rig.model.snapshot(BarRig.snap(phase, mode: mode))
            #expect(rig.model.keyAllowed == allowed, "\(phase) \(mode)")
        }
    }

    @Test func aLiveSubmitSendsAndHidesTheBar() {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(.ready, mode: .live))
        rig.open()
        rig.presented.removeAll()
        rig.type("add bread")
        #expect(rig.host.sent.count == 1)
        #expect(rig.presented == [.hide])
        #expect(!rig.model.isOpen)
    }

    @Test func aRehearsalSubmitKeepsTheBar() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.presented.removeAll()
        rig.type("add bread")
        #expect(rig.host.sent.count == 1 && rig.presented.isEmpty && rig.model.isOpen)
    }

    @Test func aLiveVoiceSubmitHidesTheBarToo() {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(.ready, mode: .live))
        rig.open()
        let effects = rig.model.submitVoice("add bread")
        #expect(effects.contains(.hide))
    }

    @Test func whileLiveIsActingTheHotkeyAndTheMenuShowTheBarPassive() {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(.working(app: "Notes"), mode: .live))
        #expect(rig.model.hotkey(captured: Apps.notes, isKey: false) == [.showPassive])
        #expect(rig.model.hotkey(captured: Apps.notes, isKey: false).isEmpty)  // open already: never .focus
        #expect(rig.model.open(captured: Apps.notes).isEmpty)
        #expect(TaskBarViewModel(rig.model).notice == AppText.liveActingBar)
        let fresh = BarRig()
        fresh.model.snapshot(BarRig.snap(.working(app: "Notes"), mode: .live))
        #expect(fresh.model.open(captured: Apps.notes) == [.showPassive])
    }

    @Test func aKeyBarIsClosedWhenLiveStartsActing() {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(.ready, mode: .live))
        rig.open()
        rig.model.snapshot(BarRig.snap(.working(app: "Notes"), mode: .live))
        #expect(rig.model.yieldKey(isKey: true) == [.hide])
        #expect(rig.model.yieldKey(isKey: false).isEmpty)
        let rehearsal = BarRig()
        rehearsal.model.snapshot(BarRig.snap(.working(app: "Notes")))
        rehearsal.open()
        #expect(rehearsal.model.yieldKey(isKey: true).isEmpty)
    }

    @Test func liveProgressKindsHaveTheirOwnLines() {
        let acting = AppChannelCodec.Progress(
            task: "tsk_0000000000000001", agent: "agt_cli", app: "com.apple.Notes", step: 1, verb: .tap,
            kind: .acting, label: "Add")
        let asking = AppChannelCodec.Progress(
            task: "tsk_0000000000000001", agent: "agt_cli", app: "com.apple.Notes", step: 2, verb: .put,
            kind: .asking, label: nil)
        #expect(TaskLines.progress(acting) == "1. Doing: click \"Add\"")
        #expect(TaskLines.progress(asking) == "2. Asking you before: type into \(AppText.hidden)")
    }
}
