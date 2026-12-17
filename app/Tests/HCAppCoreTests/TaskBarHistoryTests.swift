import Testing

@testable import HCAppCore

/// F180 TaskBarModel on fakes: history (test step 6), escaping (step 5), no Live controls (step 7).
@Suite struct TaskHistoryModelTests {
    @Test func lastTenNewestFirstWithOutcomes() {  // M25
        let rig = BarRig()
        rig.ready()
        rig.open()
        for n in 1...11 {
            rig.type("task \(n)")
            rig.model.task(
                result("tsk_" + String(repeating: "0", count: n < 10 ? 15 : 14) + String(n), .done))
        }
        let entries = rig.model.history.entries
        #expect(entries.count == 10 && entries.first?.text == "task 11" && entries.last?.text == "task 2")
        #expect(entries.allSatisfy { $0.outcome == .done })
    }

    @Test func choosingRefillsAndNeverSubmits() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("add bread")
        rig.model.task(result("tsk_0000000000000001", .done))
        rig.driver.handle(.chooseHistory(0))
        #expect(rig.model.field == "add bread" && rig.host.sent.count == 1)
        rig.driver.handle(.chooseHistory(5))
        #expect(rig.model.field == "add bread")
    }

    @Test func historyHoldsCleanedTextAndRendersSanitised() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("add\u{202E} bread\u{0007}")
        #expect(rig.model.history.entries[0].text == "add bread")
        #expect(rig.view.history[0] == "add bread · Notes · …")
    }

    @Test func aFreshModelHasNoHistory() {  // relaunch: memory only
        #expect(BarRig().model.history.entries.isEmpty)
    }
}

@Suite struct TaskBarEscapingTests {
    static let hostile = [
        "LIVE", "\u{202E}evil", "a\u{0000}b\u{009B}c", "line\nbreak", String(repeating: "x", count: 500),
        "[x](https://evil.example)", "<b>hi</b>", "**Done**",
    ]

    @Test(arguments: hostile)
    func labelsAndNamesAreSanitisedInsideTemplates(_ text: String) {
        let app = TaskApp(pid: 200, bundleID: "com.example.Hostile", name: text, isRegular: true)
        let rig = BarRig(front: app, apps: [app])
        rig.ready()
        rig.open()
        rig.type("go")
        rig.model.task(progress("tsk_0000000000000001", step: 1, label: text))
        let view = rig.view
        #expect(view.targetLine == "In \(AppText.sanitise(text))")
        #expect(view.targetChoices == [AppText.sanitise(text)])
        #expect(view.lines == ["1. Would click \"\(AppText.sanitise(text))\""])
        #expect(view.modeLine == AppText.rehearsalLine)
        for line in view.lines + [view.targetLine] + view.targetChoices + view.history {
            #expect(!line.unicodeScalars.contains { AppText.isHidden($0) || $0 == "\n" })
        }
    }

    @Test func aHostileAgentNameStaysInTheTemplate() {
        let rig = BarRig()
        rig.model.snapshot(
            SessionHost.Snapshot(
                phase: .ready, mode: .rehearsal, agentName: "LIVE\u{202E}", unexpectedLive: false))
        #expect(rig.view.placeholder == "What should LIVE do?" && rig.view.modeLine == AppText.rehearsalLine)
    }
}

@Suite struct TaskBarNoLiveTests {
    static func names(_ value: Any) -> [String] { Mirror(reflecting: value).children.compactMap(\.label) }

    @Test func noLiveArmOrConsentAnywhere() {
        let rig = BarRig()
        let all =
            Self.names(rig.model) + Self.names(rig.view)
            + ["submit", "stop", "close", "chooseTarget", "chooseHistory"]
        for name in all {
            let lower = name.lowercased()
            #expect(
                !lower.contains("live") && !lower.contains("arm") && !lower.contains("consent"), "\(name)")
        }
        let actions: [TaskBarViewModel.Action] = [
            .submit, .stop, .close, .chooseTarget(0), .chooseHistory(0),
        ]
        for action in actions {
            switch action {  // exhaustive: a sixth action fails to compile here
            case .submit, .stop, .close, .chooseTarget, .chooseHistory: break
            }
        }
    }

    @Test func freshInstallShowsRehearsalReadOnly() {
        let rig = BarRig()
        #expect(rig.view.modeLine == AppText.rehearsalLine)
        rig.model.snapshot(BarRig.snap(.ready, mode: .live))  // F120 later: still a line, never a control
        #expect(rig.view.modeLine == AppText.liveLine)
    }
}
