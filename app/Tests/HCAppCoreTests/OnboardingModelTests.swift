import Testing

@testable import HCAppCore

final class FakePermissions: PermissionProbe {
    var states: [Permission: PermissionState] = [:]
    private(set) var reads = 0

    func state(_ permission: Permission) -> PermissionState {
        reads += 1
        return states[permission] ?? (permission == .microphone ? .undetermined : .missing)
    }

    func grantAll() { for permission in Permission.allCases { states[permission] = .granted } }
}

@MainActor
@Suite struct OnboardingModelTests {
    let probe = FakePermissions()
    let store = FakeSettings()

    func make(_ launch: LaunchOrigin = .app) -> OnboardingModel {
        OnboardingModel(probe: probe, store: store, launch: launch)
    }

    static func ready() -> SessionHost.Snapshot {
        var snapshot = SessionHost.Snapshot(
            phase: .ready, mode: .live, agentName: "cli", unexpectedLive: false)
        snapshot.routing = .saved(provider: "anthropic", model: "claude-sonnet-5-6", customHost: nil)
        return snapshot
    }

    static func result(_ id: String, _ outcome: AppChannelCodec.Outcome) -> TaskEvent {
        .brain(
            .result(.init(task: id, agent: "agt_cli", outcome: outcome, reason: nil, planned: 2, denied: 0)))
    }

    // --- the step machine -----------------------------------------------------------------------------------

    @Test func firstLaunchStartsAtWelcomeAndShows() {
        let model = make()
        #expect(model.showAtLaunch && model.step == .welcome)
        #expect(model.open() == [.show])
    }

    @Test func continueOnlyWhenTheStepIsDoneAndBackGoesBack() {
        let model = make()
        #expect(model.next().isEmpty && model.step == .intro)
        #expect(model.next().isEmpty && model.step == .permissions)
        #expect(model.next().isEmpty && model.step == .permissions)  // nothing granted: Continue does nothing
        probe.grantAll()
        model.refresh()
        _ = model.next()
        #expect(model.step == .speech)
        model.back()
        #expect(model.step == .permissions)
    }

    @Test func everyStepButDoneSkipsAndTheLastFinishes() {
        let model = make()
        for step in OnboardingStep.allCases.dropLast() {
            #expect(model.step == step)
            #expect(model.skip().isEmpty)
        }
        #expect(model.step == .done)
        #expect(model.skip().isEmpty && model.step == .done)  // Done can't be skipped
        #expect(model.progress.skipped == [.permissions, .speech, .model, .practice])
        #expect(model.next() == [.hide])
        #expect(!model.showAtLaunch)
        #expect(!make().showAtLaunch)  // stored
    }

    @Test func progressResumesAfterARelaunch() {
        let model = make()
        _ = model.next()
        _ = model.next()
        #expect(model.permissionClicked(.accessibility) == [.openSettings(.accessibility)])
        _ = model.skip()
        let again = make()
        #expect(again.step == .speech && again.showAtLaunch)
        #expect(again.progress.skipped == [.permissions] && again.progress.asked == [.accessibility])
    }

    @Test func aFinishedSetupOpenedFromTheMenuStartsAgainFromTheTop() {
        let model = make()
        for _ in 0..<6 { _ = model.skip() }
        _ = model.next()
        #expect(model.open() == [.show] && model.step == .welcome)
    }

    @Test(arguments: [
        "", "v2;step=done;skipped=;asked=;done=1", "v1;step=nope;skipped=;asked=;done=0",
        "v1;step=model;skipped=bogus;asked=;done=0", "v1;step=model;skipped=;asked=;done=2",
        String(repeating: "x", count: 600),
    ])
    func unreadableProgressStartsFresh(_ stored: String) {
        #expect(OnboardingProgress(decoding: stored) == nil)
    }

    @Test func progressRoundTrips() {
        var progress = OnboardingProgress()
        progress.step = .model
        progress.skipped = [.speech, .permissions]
        progress.asked = [.screenRecording, .accessibility]
        #expect(
            progress.encoded
                == "v1;step=model;skipped=permissions,speech;asked=accessibility,screenRecording;done=0")
        #expect(OnboardingProgress(decoding: progress.encoded) == progress)
    }

    // --- permissions ----------------------------------------------------------------------------------------

    @Test func readingPermissionsNeverReturnsAnEffect() {
        let model = make()
        let reads = probe.reads
        model.refresh()
        #expect(probe.reads == reads + Permission.allCases.count)
        // refresh has no return value: polling can't ask or open anything (the type says so); the board neither
        _ = OnboardingBoard(model)
    }

    @Test func clicksOpenSettingsAndOnlyTheMicrophoneIsAsked() {
        let model = make()
        for permission in [Permission.accessibility, .inputMonitoring, .screenRecording] {
            #expect(model.permissionClicked(permission) == [.openSettings(permission)])
            #expect(model.permissionClicked(permission) == [.openSettings(permission)])
        }
        #expect(model.permissionClicked(.microphone) == [.ask(.microphone)])  // undetermined
        probe.states[.microphone] = .missing  // denied: only Settings can turn it on
        model.refresh()
        #expect(model.permissionClicked(.microphone) == [.openSettings(.microphone)])
        probe.grantAll()
        model.refresh()
        for permission in Permission.allCases { #expect(model.permissionClicked(permission).isEmpty) }
    }

    @Test func aGrantTicksLiveAndClearsTheSkip() {
        let model = make()
        _ = model.next()
        _ = model.next()
        _ = model.skip()
        #expect(model.progress.skipped == [.permissions])
        probe.grantAll()
        model.refresh()
        #expect(model.progress.skipped.isEmpty)
        #expect(OnboardingProgress(decoding: store.values[OnboardingProgress.defaultsKey])?.skipped == [])
    }

    @Test func theMicrophoneIsOptionalForThePermissionsStep() {
        let model = make()
        for permission in [Permission.accessibility, .inputMonitoring, .screenRecording] {
            probe.states[permission] = .granted
        }
        model.refresh()
        #expect(model.isComplete(.permissions))
    }

    @Test func helpIsOfferedOnlyAfterAskingAndWhileStillOff() {
        let model = make()
        #expect(!model.helpOffered(.accessibility))
        _ = model.permissionClicked(.accessibility)
        #expect(model.helpOffered(.accessibility))
        _ = model.next()
        _ = model.next()
        model.toggleHelp(.accessibility)
        let row = OnboardingBoard(model).rows[0]
        #expect(row.helpLink == AppText.permissionHelpLink && row.helpSteps.count == 3)
        #expect(row.helpSteps[0].contains("click − to remove"))
        #expect(row.helpSteps[1].contains("Finder or the Dock"))
        probe.states[.accessibility] = .granted
        model.refresh()
        #expect(!model.helpOffered(.accessibility))
    }

    @Test func aTerminalLaunchIsDetectedAndSaid() {
        #expect(LaunchOrigin.detect(parentPID: 1, environment: [:]) == .app)
        #expect(LaunchOrigin.detect(parentPID: 4242, environment: [:]) == .terminal)
        #expect(
            LaunchOrigin.detect(parentPID: 1, environment: ["TERM_PROGRAM": "Apple_Terminal"]) == .terminal)
        #expect(LaunchOrigin.detect(parentPID: 1, environment: ["TERM": "xterm-256color"]) == .terminal)
        let model = make(.terminal)
        _ = model.next()
        _ = model.next()
        #expect(OnboardingBoard(model).banner == AppText.terminalLaunch)
        #expect(OnboardingBoard(make(.app)).banner == nil)
    }

    @Test func settingsLinksOpenThePrivacyPanes() {
        #expect(Permission.accessibility.settingsURL.hasSuffix("?Privacy_Accessibility"))
        #expect(Permission.inputMonitoring.settingsURL.hasSuffix("?Privacy_ListenEvent"))
        #expect(Permission.screenRecording.settingsURL.hasSuffix("?Privacy_ScreenCapture"))
        #expect(Permission.microphone.settingsURL.hasSuffix("?Privacy_Microphone"))
        for permission in Permission.allCases {
            #expect(
                permission.settingsURL.hasPrefix("x-apple.systempreferences:com.apple.preference.security?"))
        }
    }

    // --- skip consequences ----------------------------------------------------------------------------------

    @Test func eachMissingPermissionStatesItsConsequence() {
        let model = make()
        _ = model.next()
        _ = model.next()
        let all = OnboardingBoard(model).consequence ?? ""
        #expect(all.contains("can't click or type"))
        #expect(all.contains("Esc Esc can't stop"))
        #expect(all.contains("can't see your screen"))
        #expect(!all.contains("microphone"))  // optional: not a reason to warn
        probe.states[.accessibility] = .granted
        probe.states[.screenRecording] = .granted
        model.refresh()
        #expect(OnboardingBoard(model).consequence == AppText.permissionConsequence(.inputMonitoring))
        probe.states[.inputMonitoring] = .granted
        model.refresh()
        let board = OnboardingBoard(model)
        #expect(board.consequence == nil && board.skip == nil && board.primaryEnabled)
    }

    @Test func otherStepsStateTheirConsequence() {
        let model = make()
        for _ in 0..<3 { _ = model.skip() }
        #expect(model.step == .speech)
        #expect(OnboardingBoard(model).consequence?.contains("can't understand your voice") == true)
        _ = model.skip()
        #expect(OnboardingBoard(model).consequence?.contains("can't do anything") == true)
        _ = model.skip()
        #expect(OnboardingBoard(model).consequence?.contains("press ⌃⌥V and talk") == true)
        _ = model.skip()
        let done = OnboardingBoard(model)
        #expect(done.left == ["Turn on the permissions", "Download speech", "Set up a model"])
        #expect(done.keys == ["⌃", "⌥", "V"] && done.body.contains("Press ⌃⌥V and talk"))
    }

    @Test func theScreenRecordingRowDisclosesScreenshots() {
        let model = make()
        _ = model.next()
        _ = model.next()
        let row = OnboardingBoard(model).rows.first { $0.permission == .screenRecording }
        #expect(row?.note?.contains("sent to Anthropic") == true)
        #expect(row?.note?.contains("Private mode and password managers are never captured") == true)
    }

    @Test func copyNamesTheAgentThroughAgentName() {
        #expect(AppText.onboardingTitle(.welcome) == "Meet \(AgentName.current)")
    }

    // --- speech and model -----------------------------------------------------------------------------------

    @Test func speechDownloadsOnlyFromAClickOnAnOffer() {
        let model = make()
        #expect(model.downloadSpeechClicked().isEmpty)
        model.speech = .offer(name: "English")
        #expect(model.downloadSpeechClicked() == [.downloadSpeech])
        model.speech = .downloading(name: "English", percent: 40)
        #expect(model.downloadSpeechClicked().isEmpty && !model.isComplete(.speech))
        model.speech = .installed
        #expect(model.isComplete(.speech))
    }

    @Test func theModelStepIsDoneWithASavedChoiceAndNoKeyProblem() {
        let model = make()
        #expect(!model.modelReady)
        model.snapshot = Self.ready()
        #expect(model.modelReady)
        model.snapshot.keyIssue = .invalid
        #expect(!model.modelReady)
        #expect(model.setUpModelClicked() == [.openModelSetup])
    }

    // --- practice -------------------------------------------------------------------------------------------

    @Test func practiceWaitsForAccessibilityAndAModel() {
        let model = make()
        #expect(model.practiceBlock == .accessibility && model.tryPractice().isEmpty)
        probe.states[.accessibility] = .granted
        model.refresh()
        #expect(model.practiceBlock == .model)
        model.snapshot = Self.ready()
        model.snapshot.phase = .starting
        #expect(model.practiceBlock == .starting)
        model.snapshot.phase = .ready
        #expect(model.practiceBlock == nil)
    }

    @Test func practiceNeverReplacesTheUsersTaskOrTakesTheirBar() {
        probe.grantAll()
        let model = make()
        model.snapshot = Self.ready()
        model.snapshot.phase = .working(app: "Mail")
        #expect(model.practiceBlock == .busy && model.tryPractice().isEmpty)
        model.snapshot.phase = .ready
        model.taskBarBusy = true
        #expect(model.practiceBlock == .busy && model.tryPractice().isEmpty)
        model.taskBarBusy = false
        #expect(model.tryPractice() == [.practice(OnboardingModel.practiceTask)])
    }

    @Test func practiceRunsOnceThroughTheBarAndFinishesOnItsResult() {
        probe.grantAll()
        let model = make()
        model.snapshot = Self.ready()
        #expect(model.tryPractice() == [.practice(OnboardingModel.practiceTask)])
        #expect(model.tryPractice().isEmpty)  // a double click sends once
        model.sent(id: "tsk_1")
        #expect(model.practice == .running(id: "tsk_1"))
        #expect(model.stopClicked() == [.stop])
        model.task(Self.result("tsk_other", .done))
        #expect(model.practice == .running(id: "tsk_1"))
        model.task(Self.result("tsk_1", .done))
        #expect(model.practice == .finished(.done) && model.isComplete(.practice))
    }

    @Test func aStoppedOrRefusedPracticeCanBeTriedAgain() {
        probe.grantAll()
        let model = make()
        model.snapshot = Self.ready()
        _ = model.tryPractice()
        model.practiceNotSent()
        #expect(model.practice == .notSent)
        #expect(model.tryPractice().count == 1)
        model.sent(id: "tsk_2")
        model.task(.treeEnded(nil, stopIssued: true))
        #expect(model.practice == .finished(.stopped) && !model.isComplete(.practice))
        #expect(model.tryPractice().count == 1)
    }

    @Test func thePracticeBoardShowsStopWhileRunning() {
        probe.grantAll()
        let model = make()
        model.snapshot = Self.ready()
        for _ in 0..<5 { _ = model.skip() }
        #expect(model.step == .practice)
        #expect(OnboardingBoard(model).action == AppText.onboardingTryIt)
        _ = model.tryPractice()
        model.sent(id: "tsk_3")
        let board = OnboardingBoard(model)
        #expect(board.stopVisible && board.action == nil && board.tile == .acting)
        model.task(Self.result("tsk_3", .done))
        #expect(OnboardingBoard(model).primaryEnabled && !OnboardingBoard(model).stopVisible)
    }

    @Test func theMenuOffersSetup() {
        let model = MenuModel(.initial, build: "ad-hoc signed")
        #expect(model.items.contains { $0.title == AppText.setUpHandcuffs && $0.action == .openOnboarding })
    }
}
