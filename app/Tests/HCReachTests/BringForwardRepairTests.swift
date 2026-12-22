import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// reach-any (ADR 0070): the bring-forward reaches an app whose window isn't in front: on another Space, in full
/// screen, minimized, hidden, with no window yet, or already the frontmost app with nothing showing.
extension HCReachTests {
    /// Notes with no window at all (Stage Manager off): Reach says `off_space`.
    private static func noWindow(front: Int32 = BringForwardScenario.home) -> BringForwardScenario {
        let s = BringForwardScenario()
        s.workspace.stageManager = false
        s.workspace.windowsByPID[notesPID] = []
        s.windows = FakeWindowRepair()
        if front != BringForwardScenario.home { s.activator.schedule(front: front, at: .zero) }
        return s
    }

    private static func run(_ s: BringForwardScenario, hold: Bool = true) -> BringForwardReport {
        s.run(waitMs: 2000, hold: hold)
    }

    @Test func thePlanFollowsTheFreshCheck() {
        #expect(WindowRepairPlan.plan(code: .offSpace, hidden: false, axWindows: 0, serverWindows: 0).reopen)
        #expect(
            !WindowRepairPlan.plan(code: .offSpace, hidden: false, axWindows: nil, serverWindows: 0).reopen)
        #expect(
            !WindowRepairPlan.plan(code: .offSpace, hidden: false, axWindows: 0, serverWindows: nil).reopen)
        // A Stage Manager strip app has window-server windows: never reopened (no stray untitled document).
        #expect(WindowRepairPlan.plan(code: .offStage, hidden: false, axWindows: 0, serverWindows: 1).isEmpty)
        #expect(
            WindowRepairPlan.plan(code: .minimized, hidden: true, axWindows: 1, serverWindows: 1)
                == WindowRepairPlan(unhide: true, unminimize: true, reopen: false))
        #expect(
            WindowRepairPlan.plan(code: .fullscreen, hidden: false, axWindows: 1, serverWindows: 1).isEmpty)
    }

    /// Granola, live 2026-12-22: running, no window, another app in front. Reopen, activate, wait for the window
    /// past the old 300 ms cap, and hold it in front.
    @Test func aRunningAppWithNoWindowIsReopenedThenHeld() throws {
        let s = Self.noWindow()
        s.reachable(at: .milliseconds(900))
        let report = Self.run(s)
        #expect(report.outcome == .ok)
        #expect(report.span.repairs == [.reopen])
        #expect(s.windows?.calls == [.reopen(notesPID, notesID)])
        #expect(s.activations(of: notesPID) == 1)
        #expect(report.hold != nil && !report.span.inPlace)
        #expect(try #require(report.span.reachUs) >= 900_000)
    }

    @Test func withoutTheWindowBackendOffSpaceIsStillRefused() {
        let s = Self.noWindow()
        s.windows = nil
        #expect(Self.run(s).outcome == .refused(.unreachable(.offSpace)))
        #expect(s.activator.activateCalls.isEmpty)
    }

    /// After a launch the app is already in front but has no window: fixed in place, nothing activated, no hold.
    @Test func aFrontmostAppWithNoWindowIsFixedInPlace() throws {
        let s = Self.noWindow(front: notesPID)
        s.reachable(at: .milliseconds(600))
        let report = Self.run(s)
        #expect(report.outcome == .ok)
        #expect(report.span.inPlace && report.span.focusChange)
        #expect(report.span.repairs == [.reopen])
        #expect(s.activator.activateCalls.isEmpty)
        #expect(report.hold == nil)
        #expect(try #require(report.span.reachUs) >= 600_000)
    }

    @Test func aFrontmostAppThatNeverShowsAWindowTimesOutWithinTheCap() {
        let s = Self.noWindow(front: notesPID)
        let start = s.clock.elapsed
        let report = Self.run(s)
        #expect(report.outcome == .timedOut)
        #expect(report.span.targetFrontUs == 0)  // the wire answers `timeout` (the target was in front)
        #expect(s.clock.elapsed - start <= .milliseconds(2100))
        #expect(s.activator.activateCalls.isEmpty)
    }

    @Test func theInPlaceWaitStopsWhenTheUserMovesOn() {
        let s = Self.noWindow(front: notesPID)
        s.activator.schedule(front: BringForwardScenario.safari, at: .milliseconds(100))
        let report = Self.run(s)
        #expect(report.outcome == .refused(.userSwitched))
        #expect(s.clock.elapsed < .milliseconds(200))
    }

    @Test func theInPlaceWaitStopsOnAStop() {
        let s = Self.noWindow(front: notesPID)
        s.timeline.at(.milliseconds(50)) { [s] in s.stopped = true }
        #expect(Self.run(s).outcome == .refused(.stopped))
    }

    @Test func aMinimizedWindowIsUnminimizedThenBroughtForward() {
        let s = BringForwardScenario()
        s.workspace.stageManager = false
        s.workspace.windowsByPID[notesPID] = [window(onScreen: false, minimized: true)]
        s.ax.result = .success(1)
        let fake = FakeWindowRepair()
        s.windows = fake
        fake.effects[.unminimize] = { [s] in
            s.timeline.at(s.clock.elapsed + .milliseconds(450)) {
                s.workspace.windowsByPID[notesPID] = [window(onScreen: true)]
            }
        }
        let report = Self.run(s)
        #expect(report.outcome == .ok)
        #expect(report.span.repairs == [.unminimize])
        #expect(fake.calls == [.unminimize(notesPID)])
    }

    @Test func aHiddenAppIsUnhiddenFirst() {
        let s = BringForwardScenario()
        s.workspace.stageManager = false
        s.workspace.windowsByPID[notesPID] = [window(onScreen: false)]
        s.ax.result = .success(1)
        s.activator.apps[notesPID]?.hidden = true
        s.windows = FakeWindowRepair()
        s.reachable(at: .milliseconds(120))
        let report = Self.run(s)
        #expect(report.outcome == .ok)
        #expect(report.span.repairs == [.unhide])
        #expect(s.windows?.calls == [.unhide(notesPID, notesID)])
        #expect(s.activations(of: notesPID) == 1)
    }

    /// Another Space (windows exist, none on screen): no window step, just the activation, with the long wait.
    @Test func anAppOnAnotherSpaceIsActivatedWithTheLongWait() {
        let s = BringForwardScenario()
        s.workspace.stageManager = false
        s.workspace.windowsByPID[notesPID] = [window(onScreen: false)]
        s.ax.result = .success(1)
        s.windows = FakeWindowRepair()
        s.reachable(at: .milliseconds(700))
        let report = Self.run(s)
        #expect(report.outcome == .ok)
        #expect(report.span.repairs.isEmpty)
        #expect(s.windows?.calls == [])
    }

    /// The F053 off-stage path keeps its own caps and never reopens a strip app.
    @Test func offStageKeepsItsCapsAndNeverReopens() {
        let s = BringForwardScenario()
        s.windows = FakeWindowRepair()
        let report = s.run(waitMs: 2000)
        #expect(s.windows?.calls == [])
        #expect(report.outcome == .timedOut || report.outcome == .failed(.homeNotRestored))
        #expect(s.clock.elapsed < .milliseconds(1500))
    }

    /// Security review MEDIUM: a stop during a window step sends no further step and activates nothing.
    @Test func aStopDuringAWindowStepSendsNothingMore() {
        let s = BringForwardScenario()
        s.workspace.stageManager = false
        s.workspace.windowsByPID[notesPID] = []
        s.activator.apps[notesPID]?.hidden = true
        let fake = FakeWindowRepair()
        s.windows = fake
        fake.effects[.unhide] = { [s] in s.stopped = true }
        let report = Self.run(s)
        #expect(report.outcome == .refused(.stopped))
        #expect(fake.calls == [.unhide(notesPID, notesID)])
        #expect(s.activator.activateCalls.isEmpty && report.hold == nil)
    }

    @Test func anAbortDuringAWindowStepActivatesNothing() {
        let s = BringForwardScenario()
        s.workspace.stageManager = false
        s.workspace.windowsByPID[notesPID] = []
        let fake = FakeWindowRepair()
        s.windows = fake
        fake.effects[.reopen] = { [s] in s.engine.abort() }
        let report = Self.run(s)
        #expect(report.outcome == .refused(.stopped))
        #expect(s.activator.activateCalls.isEmpty && report.hold == nil)
    }

    @Test func aStopDuringAnInPlaceStepSendsNothingMore() {
        let s = Self.noWindow(front: notesPID)
        s.activator.apps[notesPID]?.hidden = true
        let fake = try! #require(s.windows)
        fake.effects[.unhide] = { [s] in s.stopped = true }
        #expect(Self.run(s).outcome == .refused(.stopped))
        #expect(fake.calls == [.unhide(notesPID, notesID)])
    }

    @Test func limitsStayInRange() {
        var limits = BringForwardLimits()
        #expect(BringForwardLimits.valid(limits))
        limits.repairMaxWait = .milliseconds(2500)
        #expect(!BringForwardLimits.valid(limits))
        limits.repairMaxWait = .milliseconds(500)
        #expect(!BringForwardLimits.valid(limits))
    }
}
