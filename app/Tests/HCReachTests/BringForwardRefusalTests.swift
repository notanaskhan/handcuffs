import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F052 engine refusals (contract "Refusals"): the reason, and no activation at all.
extension HCReachTests {
    private static func refused(_ s: Scenario, pid: Int32? = notesPID) -> BringForwardOutcome {
        let report = s.run(pid: pid)
        #expect(s.activator.activateCalls.isEmpty, "\(report.outcome)")
        #expect(!report.span.focusChange && report.span.returnUs == nil && report.span.settleUs == 0)
        #expect(report.span.stage == .checks)
        return report.outcome
    }

    @Test func aStopBeforeTheStartReadsNothing() {
        let s = Scenario()
        s.stopped = true
        #expect(Self.refused(s) == .refused(.stopped))
        #expect(s.workspace.calls.isEmpty && s.ax.calls.isEmpty)
    }

    /// Security review MEDIUM: a stop landing after the last check but before the in-flight record must not
    /// activate the target.
    @Test func aStopRightAfterTheChecksActivatesNothing() {
        let s = Scenario()
        var calls = 0
        var latched = false
        var engine: BringForward<FakeWorkspace, FakeAXCounter, FakeActivator, ManualReachClock>?
        engine = BringForward(
            workspace: s.workspace, ax: s.ax, activator: s.activator, clock: s.clock,
            pause: { [timeline = s.timeline] in timeline.pause($0) },
            isStopped: {
                calls += 1
                if calls == 2 && !latched {
                    // The read said "not stopped"; the stop lands right after it.
                    latched = true
                    engine?.abort()
                    return false
                }
                return latched
            }, isOwn: { _, _ in false })
        let report = engine!.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "a", bundleID: notesID, pid: notesPID, waitMs: 300))
        #expect(report.outcome == .refused(.stopped))
        #expect(s.activator.activateCalls.isEmpty)
        #expect(!report.span.focusChange && report.span.returnUs == nil)
        #expect(!engine!.inProgress)
        // Evaluator LOW: the abort stays in force for the next run too.
        let second = engine!.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "b", bundleID: notesID, pid: notesPID, waitMs: 300))
        #expect(second.outcome == .refused(.stopped))
        #expect(s.activator.activateCalls.isEmpty)
    }

    /// Evaluator LOW: the run is recorded in flight before the last stop check, which comes right before the
    /// activate call (contract Rev 5). The hook sees `inProgress` on every stop read.
    @Test func theRunIsRecordedBeforeTheLastStopCheck() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        var events: [String] = []
        var engine: BringForward<FakeWorkspace, FakeAXCounter, FakeActivator, ManualReachClock>?
        engine = BringForward(
            workspace: s.workspace, ax: s.ax, activator: s.activator, clock: s.clock,
            pause: { [timeline = s.timeline] in timeline.pause($0) },
            isStopped: {
                events.append(engine!.inProgress ? "stop-check(in-flight)" : "stop-check")
                return false
            }, isOwn: { _, _ in false })
        s.activator.onActivate = { pid in
            if pid == Scenario.target { events.append("activate") }
        }
        _ = engine!.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "a", bundleID: notesID, pid: notesPID, waitMs: 300))
        let activate = try! #require(events.firstIndex(of: "activate"))
        #expect(Array(events[..<activate]) == ["stop-check", "stop-check", "stop-check(in-flight)"])
    }

    @Test func anAbortBeforeTheRunIsRespected() {
        let s = Scenario()
        s.engine.abort()
        #expect(Self.refused(s) == .refused(.stopped))
        #expect(s.workspace.calls.isEmpty)
        #expect(s.run().outcome == .refused(.stopped))  // and the run after that
        #expect(s.activator.activateCalls.isEmpty)
    }

    @Test func anAlreadyReachableAppIsANoOp() {
        let s = Scenario()
        s.workspace.windowsByPID[notesPID] = [window(onScreen: true)]
        s.ax.result = .success(1)
        let report = s.run()
        #expect(report.outcome == .alreadyReachable)
        #expect(report.span.reachUs == 0 && report.span.returnUs == nil && !report.span.focusChange)
        #expect(s.activator.activateCalls.isEmpty)
    }

    @Test func otherSpaceMinimizedAndFullscreenAreRefused() {
        let offSpace = Scenario()
        offSpace.workspace.stageManager = false
        #expect(Self.refused(offSpace) == .refused(.unreachable(.offSpace)))
        let minimized = Scenario()
        minimized.workspace.windowsByPID[notesPID] = [window(onScreen: false, minimized: true)]
        #expect(Self.refused(minimized) == .refused(.unreachable(.minimized)))
        let fullscreen = Scenario()
        fullscreen.workspace.windowsByPID[notesPID] = [window(onScreen: false, fullscreen: true)]
        #expect(Self.refused(fullscreen) == .refused(.unreachable(.fullscreen)))
    }

    @Test func aTargetNotRunningMakesNoAXCall() {
        let s = Scenario()
        s.workspace.apps = []
        #expect(Self.refused(s) == .refused(.notRunning))
        #expect(s.ax.calls.isEmpty)
    }

    @Test func pidReuseIsNotRunning() {
        let bundle = Scenario()
        bundle.activator.apps[Scenario.target]?.bundleID = "com.example.Other"
        #expect(Self.refused(bundle) == .refused(.notRunning))
        let launch = Scenario()
        launch.activator.apps[Scenario.target]?.launchDate = Date(timeIntervalSince1970: 1)
        #expect(Self.refused(launch) == .refused(.notRunning))
        let gone = Scenario()
        gone.activator.apps[Scenario.target] = nil
        #expect(Self.refused(gone) == .refused(.notRunning))
    }

    @Test func hiddenAccessoryAndOwnTargetsAreRefused() {
        let hidden = Scenario()
        hidden.activator.apps[Scenario.target]?.hidden = true
        #expect(Self.refused(hidden) == .refused(.hidden))
        let accessory = Scenario()
        accessory.activator.apps[Scenario.target]?.regular = false
        #expect(Self.refused(accessory) == .refused(.notActivatable))
        let own = Scenario()
        own.ownPIDs = [Scenario.target]
        #expect(Self.refused(own) == .refused(.ownApp))
    }

    @Test func anUnknownOrUnusableHomeIsRefused() {
        let unknown = Scenario()
        unknown.activator.schedule(front: nil, at: .zero)
        #expect(Self.refused(unknown) == .refused(.noHome))
        let accessoryHome = Scenario()
        accessoryHome.activator.schedule(front: Scenario.accessory, at: .zero)
        #expect(Self.refused(accessoryHome) == .refused(.noHome))
        let noFacts = Scenario()
        noFacts.activator.apps[Scenario.home] = nil
        #expect(Self.refused(noFacts) == .refused(.noHome))
        let front = Scenario()
        front.activator.schedule(front: Scenario.target, at: .zero)
        #expect(Self.refused(front) == .refused(.targetIsFrontmost))
    }

    @Test func accessibilityNotGrantedIsRefusedNotThrown() {
        let s = Scenario()
        s.ax.result = .failure(.apiDisabled)
        #expect(Self.refused(s) == .refused(.notTrusted))
    }

    @Test func aNullPidResolvesThroughReach() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        #expect(s.run(pid: nil).outcome == .ok)
        let two = Scenario()
        two.workspace.apps = [notesApp(), notesApp(pid: 777)]
        #expect(Self.refused(two, pid: nil) == .refused(.unreachable(.offSpace)))
    }

    @Test func reachableNowChecksIdentityAndTheOKTestOnly() {
        let s = Scenario()
        // Stage Manager off: the CG-only test, no frame read (Rev 6; the on/unknown case is in
        // BringForwardStageTests).
        s.workspace.stageManager = false
        func now(launch: Date? = notesLaunch, bundle: String = notesID) -> ReachNow {
            Reach.reachableNow(
                pid: notesPID, bundleID: bundle, launchDate: launch, workspace: s.workspace, ax: s.ax,
                axTimeout: 0.02)
        }
        #expect(now() == .notYet)
        s.workspace.windowsByPID[notesPID] = [window(onScreen: true)]
        #expect(now() == .notYet)  // AX count still 0
        s.ax.result = .success(1)
        #expect(now() == .reachable)
        #expect(now(launch: Date(timeIntervalSince1970: 5)) == .gone)
        #expect(now(bundle: "com.example.Other") == .gone)
        s.ax.result = .failure(.failed(-25204))
        #expect(now() == .notYet)
        s.ax.result = .success(1)
        s.workspace.windowListAvailable = false
        #expect(now() == .notYet)
        s.workspace.apps = []
        #expect(now() == .gone)
        #expect(s.workspace.windowStateCalls.isEmpty)
        #expect(s.ax.calls.allSatisfy { $0.timeout == 0.02 })
    }
}
