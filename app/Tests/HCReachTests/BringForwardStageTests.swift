import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F052 contract Rev 6: the bring-forward poll applies fix-off-stage's `Reach.onStage` under Stage Manager on
/// or unknown. A strip app keeps a normal AX window, and its only on-screen CG window is the thumbnail, so the
/// CG-only test would call it reachable at once and nothing would come forward.
extension HCReachTests {
    /// The AX frame of Notes' window in the scenario (`window()` bounds).
    static let stageFrame = Rect(x: 10, y: 20, w: 800, h: 600)
    static let stripThumbnail = Rect(x: -177, y: 238, w: 95, h: 115)

    static func thumbnailWindow() -> FakeWindow {
        FakeWindow(
            facts: WindowFacts(
                ownerPID: notesPID, onScreen: true, layer: 0, bounds: stripThumbnail, alpha: 1.0))
    }

    /// Notes in the strip: one AX window at its full frame, only the thumbnail on screen.
    static func stripScenario() -> Scenario {
        let s = Scenario()
        s.workspace.windowsByPID[notesPID] = [thumbnailWindow()]
        s.workspace.statesOverride = [AXWindowState(bounds: stageFrame, minimized: false, fullscreen: false)]
        s.ax.result = .success(1)
        return s
    }

    /// At `time` Notes' window is on stage at its AX frame.
    static func onStage(_ s: Scenario, at time: Duration) {
        s.timeline.at(time) { [workspace = s.workspace] in
            workspace.windowsByPID[notesPID] = [window(onScreen: true)]
        }
    }

    @Test func aStripAppIsNotReachableUntilItsWindowIsOnStage() {
        let s = Self.stripScenario()
        Self.onStage(s, at: .milliseconds(145))
        let report = s.run()
        #expect(report.outcome == .ok)
        #expect(report.span.reachUs == 145_000)
        #expect(report.span.totalUs == 210_000)
    }

    @Test func stageManagerUnknownDuringTheWaitStillNeedsOnStage() {
        let s = Self.stripScenario()
        s.timeline.at(.milliseconds(1)) { [workspace = s.workspace] in workspace.stageManager = nil }
        Self.onStage(s, at: .milliseconds(145))
        #expect(s.run().span.reachUs == 145_000)
    }

    @Test func aStripAppThatNeverComesOnStageTimesOut() {
        let s = Self.stripScenario()
        let report = s.run()
        #expect(report.outcome == .timedOut)
        #expect(report.span.reachUs == nil)
    }

    // Rev 7: Stage Manager's strip-to-stage animation can take longer than 300 ms (live run, 2026-12-17).

    /// Live trace, 2026-12-17: the app's own `AXFrontmost` reads 1 as soon as it has taken the activation,
    /// about 180–190 ms before its window is on stage. It may extend the wait and mark the target as seen,
    /// but on its own it never makes the target reachable: only `onStage` does.
    @Test func theAppsOwnFrontmostAloneNeverMakesItReachable() {
        let s = Self.stripScenario()
        s.activator.landing[Scenario.target] = .zero  // AXFrontmost true from the first poll
        Self.onStage(s, at: .milliseconds(190))
        var polls: [BringForwardPoll] = []
        let engine = BringForward(
            workspace: s.workspace, ax: s.ax, activator: s.activator, clock: s.clock,
            pause: { [timeline = s.timeline] in timeline.pause($0) }, isStopped: { false },
            isOwn: { _, _ in false }, onPoll: { polls.append($0) })
        let report = engine.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "a", bundleID: notesID, pid: notesPID, waitMs: 1000))
        #expect(report.outcome == .ok)
        #expect(report.span.targetFrontUs == 5_000 && report.span.reachUs == 190_000)
        let beforeStage = polls.filter { $0.elapsedUs < 190_000 }
        #expect(beforeStage.count == 37)
        #expect(beforeStage.allSatisfy { $0.front == .target && $0.reach == .notYet })
        // With the thumbnail still in the strip, the reach poll stays notYet however often the app says it's
        // frontmost.
        #expect(
            Reach.reachableNow(
                pid: notesPID, bundleID: notesID, launchDate: notesLaunch,
                workspace: Self.stripScenario().workspace, ax: FakeAXCounter(count: 1), axTimeout: 0.02)
                == .notYet)
    }

    @Test func aSlowStageArrivalIsWaitedForWhenTheTargetIsFront() {
        let s = Self.stripScenario()
        Self.onStage(s, at: .milliseconds(600))
        let report = s.run(waitMs: 1000)
        #expect(report.outcome == .ok)
        #expect(report.span.stageExtended)
        #expect(report.span.targetFrontUs == 20_000)
        #expect(report.span.reachUs == 600_000)
        #expect(report.span.totalUs == 665_000)
    }

    @Test func theStageExtensionIsBoundedAndNeedsTheTargetInFront() {
        let bounded = Self.stripScenario()
        let report = bounded.run(waitMs: 2000)
        #expect(report.outcome == .timedOut && report.span.stageExtended)
        #expect(report.span.totalUs - (report.span.returnUs ?? 0) == 800_000)
        let notFront = Self.stripScenario()
        notFront.activator.landing[Scenario.target] = nil
        Self.onStage(notFront, at: .milliseconds(600))
        let early = notFront.run(waitMs: 1000)
        #expect(early.outcome == .timedOut && !early.span.stageExtended)
        #expect(early.span.totalUs == 300_000)
    }

    @Test func theBrainsWaitIsStillTheCeiling() {
        let s = Self.stripScenario()
        Self.onStage(s, at: .milliseconds(600))
        let report = s.run(waitMs: 300)
        #expect(report.outcome == .timedOut)
        #expect(report.span.totalUs - (report.span.returnUs ?? 0) == 300_000)
        let between = Self.stripScenario()
        let capped = between.run(waitMs: 500)
        #expect(capped.span.totalUs - (capped.span.returnUs ?? 0) == 500_000)
    }

    @Test func noStageExtensionWithStageManagerOff() {
        let s = Self.stripScenario()
        s.activator.onActivate = { [workspace = s.workspace] _ in workspace.stageManager = false }
        s.workspace.windowsByPID[notesPID] = [Self.thumbnailWindow()]
        s.ax.result = .success(0)  // never reachable
        let report = s.run(waitMs: 1000)
        #expect(!report.span.stageExtended)
        #expect(report.span.totalUs - (report.span.returnUs ?? 0) == 300_000)
    }

    @Test func eachPollIsReportedForTheTrace() {
        let s = Self.stripScenario()
        Self.onStage(s, at: .milliseconds(600))
        var polls: [BringForwardPoll] = []
        let engine = BringForward(
            workspace: s.workspace, ax: s.ax, activator: s.activator, clock: s.clock,
            pause: { [timeline = s.timeline] in timeline.pause($0) }, isStopped: { false },
            isOwn: { _, _ in false }, onPoll: { polls.append($0) })
        let report = engine.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "a", bundleID: notesID, pid: notesPID, waitMs: 1000))
        #expect(report.outcome == .ok)
        #expect(polls.count == 120)  // every 5 ms up to 600 ms
        #expect(polls.first?.deadlineUs == 300_000 && polls.first?.front == .home)
        #expect(polls.first { $0.front == .target }?.elapsedUs == 20_000)
        #expect(polls.first { $0.front == .target }?.deadlineUs == 800_000)
        #expect(
            polls.last
                == BringForwardPoll(
                    elapsedUs: 600_000, deadlineUs: 800_000, front: .target, reach: .reachable))
    }

    @Test func reachableNowUsesOnStageUnlessStageManagerIsOff() {
        let s = Self.stripScenario()
        func now() -> ReachNow {
            Reach.reachableNow(
                pid: notesPID, bundleID: notesID, launchDate: notesLaunch, workspace: s.workspace, ax: s.ax,
                axTimeout: 0.02)
        }
        #expect(now() == .notYet)
        s.workspace.stageManager = nil
        #expect(now() == .notYet)
        s.workspace.stageManager = false
        let before = s.workspace.windowStateCalls.count
        // F179 (d): the preference is writable by any app, so "off" never skips the window-server strip
        // test: the thumbnail is still not reachable, and no frame is read for it.
        #expect(now() == .notYet)
        #expect(s.workspace.windowStateCalls.count == before)
        s.workspace.windowsByPID[notesPID] = [window(onScreen: true)]
        #expect(now() == .reachable)  // Stage Manager off with real stage evidence: no frame read
        #expect(s.workspace.windowStateCalls.count == before)
        s.workspace.stageManager = true
        #expect(now() == .reachable)
        #expect(
            s.workspace.windowStateCalls.allSatisfy {
                $0 == .windowStates(pid: notesPID, timeout: 0.02, budget: 0.02)
            })
    }

    @Test func aPartialOrFailedFrameReadIsNotYet() {
        let s = Self.stripScenario()
        s.workspace.windowsByPID[notesPID] = [window(onScreen: true)]
        func now() -> ReachNow {
            Reach.reachableNow(
                pid: notesPID, bundleID: notesID, launchDate: notesLaunch, workspace: s.workspace, ax: s.ax,
                axTimeout: 0.02)
        }
        let frame = AXWindowState(bounds: Self.stageFrame, minimized: false, fullscreen: false)
        #expect(now() == .reachable)
        s.ax.result = .success(2)  // two AX windows, one frame read: partial
        #expect(now() == .notYet)
        s.ax.result = .success(1)
        s.workspace.statesOverride = []  // the read failed
        #expect(now() == .notYet)
        s.workspace.statesOverride = [AXWindowState(bounds: nil, minimized: false, fullscreen: false)]
        #expect(now() == .notYet)
        s.workspace.statesOverride = [frame]
        #expect(now() == .reachable)
    }

    @Test func theFrameReadStaysInsideTheRemainingWait() {
        let s = Self.stripScenario()
        // F179 (d): a strip thumbnail is no stage evidence (no frame read for it), so the scenario uses a
        // mid-animation window: evidence, but covering only 13% of the AX frame, read every poll.
        s.workspace.windowsByPID[notesPID] = [
            FakeWindow(
                facts: WindowFacts(
                    ownerPID: notesPID, onScreen: true, layer: 0,
                    bounds: Rect(x: 600, y: 300, w: 300, h: 300),
                    alpha: 1.0))
        ]
        let slow = SlowWorkspace(inner: s.workspace, clock: s.clock)
        let counter = SlowCounter(inner: s.ax, clock: s.clock)
        let engine = BringForward(
            workspace: slow, ax: counter, activator: s.activator, clock: s.clock,
            pause: { [timeline = s.timeline] in timeline.pause($0) }, isStopped: { false },
            isOwn: { _, _ in false })
        // Slow only after the activate call: the wait is what's measured.
        s.activator.onActivate = { pid in
            if pid == Scenario.target {
                slow.armed = true
                counter.armed = true
            }
        }
        let report = engine.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "a", bundleID: notesID, pid: notesPID, waitMs: 300))
        #expect(report.outcome == .timedOut)
        let wait = report.span.totalUs - (report.span.returnUs ?? 0)
        // The last poll, exactly at the deadline, gets the 1 µs minimum timeout (3 µs in the worst case).
        #expect(wait >= 295_000 && wait <= 300_003)
        #expect(!slow.reads.isEmpty)
        #expect(slow.reads.allSatisfy { $0.timeout <= 0.050 && $0.budget <= $0.timeout })
    }
}

/// A workspace whose per-window AX read takes its whole budget plus one call (the documented worst case).
final class SlowWorkspace: WorkspaceBackend {
    let inner: FakeWorkspace
    let clock: ManualReachClock
    var armed = false
    private(set) var reads: [(timeout: Double, budget: Double)] = []

    init(inner: FakeWorkspace, clock: ManualReachClock) {
        self.inner = inner
        self.clock = clock
    }

    func runningApp(pid: Int32) -> RunningApp? { inner.runningApp(pid: pid) }
    func runningApps(bundleID: String) -> [RunningApp] { inner.runningApps(bundleID: bundleID) }
    func windows(pid: Int32) -> [WindowFacts]? { inner.windows(pid: pid) }
    func stageManagerActive() -> Bool? { inner.stageManagerActive() }
    func displays() -> [Rect]? { inner.displays() }

    func windowStates(pid: Int32, timeout: Double, budget: Double) -> [AXWindowState] {
        if armed {
            reads.append((timeout, budget))
            clock.advance(by: .microseconds(Int64(((timeout + budget) * 1_000_000).rounded())))
        }
        return inner.windowStates(pid: pid, timeout: timeout, budget: budget)
    }
}

/// An AX counter that takes its whole timeout and then answers.
final class SlowCounter: AXWindowCounter {
    let inner: FakeAXCounter
    let clock: ManualReachClock
    var armed = false

    init(inner: FakeAXCounter, clock: ManualReachClock) {
        self.inner = inner
        self.clock = clock
    }

    func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int {
        if armed { clock.advance(by: .microseconds(Int64((timeout * 1_000_000).rounded()))) }
        return try inner.axWindowCount(pid: pid, timeout: timeout)
    }
}
