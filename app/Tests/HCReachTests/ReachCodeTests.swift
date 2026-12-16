import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

extension HCReachTests {
    // MARK: One scenario per code

    @Test func okNeedsAXWindowsAndAnOnScreenLayerZeroWindow() throws {
        let ax = FakeAXCounter(count: 1)
        let result = try check(workspace([window(onScreen: true)]), ax)
        #expect(try check(workspace([window(onScreen: true)]), FakeAXCounter(count: 2)) == result)
        #expect(result.code == .ok)
        #expect(result.pid == notesPID)
        #expect(ax.calls.count == 1)
    }

    @Test func offSpaceWhenNothingOnScreenAndNoOtherEvidence() throws {
        #expect(try code(workspace([window(onScreen: false)]), ax: 0) == .offSpace)
    }

    @Test func minimizedWhenAWindowReportsMinimized() throws {
        #expect(try code(workspace([window(onScreen: false, minimized: true)]), ax: 0) == .minimized)
    }

    @Test func fullscreenWhenAWindowReportsFullscreen() throws {
        #expect(try code(workspace([window(onScreen: false, fullscreen: true)]), ax: 0) == .fullscreen)
    }

    @Test func offStageWhenStageManagerIsOnAndTheWindowIsParked() throws {
        #expect(try code(workspace([window(onScreen: false)], stageManager: true), ax: 0) == .offStage)
    }

    @Test func notRunningWhenNoProcessHasThePID() throws {
        let ws = FakeWorkspace(apps: [], windows: [window(onScreen: true)])
        let ax = FakeAXCounter(count: 3)
        let result = try check(ws, ax)
        #expect(result.code == .notRunning)
        #expect(result.pid == nil)
        #expect(ax.calls.isEmpty)
    }

    // MARK: Never ok without evidence (Rev 2 item 1)

    @Test func zeroAXWindowsWithNothingOnScreenIsNeverOK() throws {
        #expect(try code(workspace([window(onScreen: false)]), ax: 0) == .offSpace)
        #expect(try code(workspace([window(onScreen: false)], stageManager: true), ax: 0) == .offStage)
        #expect(try code(workspace([]), ax: 0) == .offSpace)
    }

    @Test func axWindowsButNoOnScreenWindowIsNeverOK() throws {
        #expect(try code(workspace([window(onScreen: false)]), ax: 2) == .offSpace)
        #expect(try code(workspace([]), ax: 2) == .offSpace)
        #expect(try code(workspace([window(onScreen: false, minimized: true)]), ax: 1) == .minimized)
        #expect(try code(workspace([window(onScreen: false)], stageManager: true), ax: 1) == .offStage)
    }

    @Test func onScreenWindowWithZeroAXWindowsFollowsStageManager() throws {
        #expect(try code(workspace([window(onScreen: true)], stageManager: true), ax: 0) == .offStage)
        #expect(try code(workspace([window(onScreen: true)], stageManager: false), ax: 0) == .offSpace)
    }

    @Test func stageManagerUnknownWithOnScreenWindowAndZeroAXIsOffSpace() throws {
        #expect(try code(workspace([window(onScreen: true)], stageManager: nil), ax: 0) == .offSpace)
        #expect(try code(workspace([window(onScreen: false)], stageManager: nil), ax: 0) == .offSpace)
    }

    @Test func onlyLayerZeroWindowsCountAsOnScreen() throws {
        #expect(try code(workspace([window(onScreen: true, layer: 25)]), ax: 1) == .offSpace)
        #expect(try code(workspace([window(onScreen: true, layer: -1)]), ax: 1) == .offSpace)
    }

    @Test func otherOwnersWindowsAreIgnored() throws {
        // A window from another process, even if a backend hands it over, is no evidence for this app.
        let ws = workspace([])
        ws.windowsByPID[notesPID] = [window(pid: 777, onScreen: true, minimized: true, fullscreen: true)]
        #expect(try code(ws, ax: 1) == .offSpace)
    }

    // MARK: Precedence: minimized > fullscreen > off_stage > off_space (Rev 2 item 3)

    @Test func minimizedBeatsFullscreenAndStage() throws {
        let both = window(onScreen: false, minimized: true, fullscreen: true)
        #expect(try code(workspace([both], stageManager: true), ax: 0) == .minimized)
        let split = [
            window(onScreen: false, fullscreen: true), window(onScreen: false, minimized: true, x: 900),
        ]
        #expect(try code(workspace(split, stageManager: true), ax: 0) == .minimized)
    }

    @Test func fullscreenBeatsStage() throws {
        #expect(
            try code(workspace([window(onScreen: false, fullscreen: true)], stageManager: true), ax: 0)
                == .fullscreen)
    }

    @Test func falseSignalsAreNotEvidence() throws {
        let plain = window(onScreen: false, minimized: false, fullscreen: false)
        #expect(try code(workspace([plain]), ax: 0) == .offSpace)
        #expect(try code(workspace([plain], stageManager: true), ax: 0) == .offStage)
    }

    @Test func nilSignalsFallToOffSpace() throws {
        let unknown = window(onScreen: false, minimized: nil, fullscreen: nil)
        #expect(try code(workspace([unknown], stageManager: nil), ax: 0) == .offSpace)
        #expect(try code(workspace([unknown], stageManager: false), ax: 0) == .offSpace)
    }

    @Test func okWinsWhenOneWindowIsOnScreenAndAnotherMinimized() throws {
        let mix = [window(onScreen: true), window(onScreen: false, minimized: true, x: 900)]
        #expect(try code(workspace(mix, stageManager: true), ax: 1) == .ok)
    }

    // MARK: Undecidable → off_space

    @Test func axCountFailureIsOffSpace() throws {
        let ws = workspace([window(onScreen: true, minimized: true)], stageManager: true)
        let result = try check(ws, FakeAXCounter(error: .failed(-25204)))
        #expect(result.code == .offSpace)
    }

    @Test func missingWindowListIsOffSpace() throws {
        let ws = workspace([window(onScreen: true)], stageManager: true)
        ws.windowListAvailable = false
        #expect(try code(ws, ax: 3) == .offSpace)
    }

    // MARK: AX seam (Rev 2 items 5, 6)

    @Test func axCountUsesThe150msMessagingTimeoutAndTheVerifiedPID() throws {
        #expect(Reach.axMessagingTimeout == 0.150)
        let ax = FakeAXCounter(count: 1)
        _ = try check(workspace([window(onScreen: true)]), ax)
        #expect(ax.calls.map(\.pid) == [notesPID])
        #expect(ax.calls.map(\.timeout) == [0.150])
    }

    @Test func accessibilityNotTrustedIsThrownNeverMapped() throws {
        let ws = workspace([window(onScreen: true)])
        #expect(throws: ReachError.accessibilityNotTrusted) {
            try check(ws, FakeAXCounter(error: .apiDisabled))
        }
        let parked = workspace([window(onScreen: false, minimized: true)], stageManager: true)
        #expect(throws: ReachError.accessibilityNotTrusted) {
            try check(parked, FakeAXCounter(error: .apiDisabled))
        }
    }

    // MARK: Walk race (Rev 2 item 8, finding 15)

    @Test func reconcileDowngradesOKWhenTheWalkSawNoRootWindows() {
        #expect(Reach.reconcile(code: .ok, walkedRootWindows: 0) == .offSpace)
        #expect(Reach.reconcile(code: .ok, walkedRootWindows: 1) == .ok)
        #expect(Reach.reconcile(code: .ok, walkedRootWindows: -1) == .offSpace)
        for other: ReachCode in [.offSpace, .minimized, .fullscreen, .offStage, .notRunning] {
            #expect(Reach.reconcile(code: other, walkedRootWindows: 0) == other)
            #expect(Reach.reconcile(code: other, walkedRootWindows: 5) == other)
        }
    }

    @Test func reconciledResultKeepsTheVerifiedPID() throws {
        let result = try check(workspace([window(onScreen: true)]), FakeAXCounter(count: 1))
        let raced = result.reconciled(walkedRootWindows: 0)
        #expect(raced.code == .offSpace)
        #expect(raced.pid == notesPID)
        #expect(result.reconciled(walkedRootWindows: 2) == result)
    }
}
