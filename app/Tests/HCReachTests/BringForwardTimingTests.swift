import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F052 test steps 1 and 2 (contract "Test steps", Rev 2 item 3): exact timings on the fake clock.
extension HCReachTests {
    typealias Scenario = BringForwardScenario

    @Test func reachableAt145MillisecondsGivesTheSpikeRoundTrip() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        var replyAt: Duration?
        let report = s.run()
        replyAt = s.clock.elapsed
        #expect(report.outcome == .ok)
        let span = report.span
        #expect(span.rung == .plain)
        #expect(span.focusChange)
        #expect(span.checkUs == 0 && span.activateUs == 0)
        #expect(span.targetFrontUs == 20_000)
        #expect(span.reachUs == 145_000)
        #expect(span.returnUs == 65_000)
        #expect(span.totalUs == 210_000)
        #expect(span.settleUs == 100_000)
        #expect(span.restore == .restored)
        #expect(span.stage == .done)
        #expect(span.homeBundleID == "com.apple.Terminal")
        #expect(span.agent == "agt_main" && span.actionID == "act_1" && span.targetBundleID == notesID)
        #expect((span.reachUs ?? 0) + (span.returnUs ?? 0) == span.totalUs)
        #expect(replyAt == .milliseconds(310))  // the run returns after settle
        #expect(
            s.activator.activateCalls == [
                .activate(Scenario.target, from: Scenario.home),
                .activate(Scenario.home, from: Scenario.target),
            ])
        #expect(s.front == Scenario.home)
    }

    @Test func frontButNeverReachableTimesOutAtThreeHundredAndRestores() {
        let s = Scenario()
        let report = s.run()
        #expect(report.outcome == .timedOut)
        #expect(report.span.targetFrontUs == 20_000)
        #expect(report.span.reachUs == nil)
        #expect(report.span.returnUs == 65_000)
        #expect(report.span.totalUs == 365_000)
        #expect(report.span.settleUs == 100_000)
        #expect(report.span.restore == .restored)
        #expect(s.front == Scenario.home)
    }

    @Test func neverInFrontTimesOutWithNothingToRestore() {
        let s = Scenario()
        s.activator.landing[Scenario.target] = nil
        let report = s.run()
        #expect(report.outcome == .timedOut)
        #expect(report.span.targetFrontUs == nil)
        #expect(report.span.restore == .notNeeded)
        #expect(report.span.returnUs == 0)
        #expect(report.span.totalUs == 300_000)
        #expect(report.span.settleUs == 100_000)
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func theWaitIsCappedAtThreeHundredAndHonoursAShorterOne() {
        let long = Scenario()
        // The scenario has Stage Manager on and the target in front, so a longer wait_ms reaches the Rev 7
        // Stage Manager cap (800 ms), not more.
        let longRun = long.run(waitMs: 1000)
        #expect(longRun.span.stageExtended && longRun.span.totalUs == 865_000)
        let short = Scenario()
        let report = short.run(waitMs: 100)
        #expect(report.outcome == .timedOut)
        #expect(report.span.totalUs == 165_000)
        let atTheDeadline = Scenario()
        atTheDeadline.reachable(at: .milliseconds(300))
        #expect(atTheDeadline.run().span.reachUs == 300_000)
    }

    @Test func aHungAppCannotStretchTheWaitPastItsBudget() {
        let s = Scenario()
        let hung = HungCounter(inner: s.ax, clock: s.clock)
        let engine = BringForward(
            workspace: s.workspace, ax: hung, activator: s.activator, clock: s.clock,
            pause: { [timeline = s.timeline] in timeline.pause($0) }, isStopped: { false },
            isOwn: { _, _ in false })
        hung.hungAfterStart = true
        let report = engine.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "a", bundleID: notesID, pid: notesPID, waitMs: 300))
        #expect(report.outcome == .timedOut)
        let wait = report.span.totalUs - (report.span.returnUs ?? 0)
        #expect(wait >= 300_000 && wait <= 350_000)
        #expect(hung.timeouts.dropFirst().allSatisfy { $0 <= 0.050 })
    }

    @Test func inProgressCoversTheActivateCallThroughSettleOnly() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        var seen: [Bool] = []
        s.activator.onActivate = { [unowned s] _ in seen.append(s.engine.inProgress) }
        s.timeline.at(.milliseconds(250)) { [unowned s] in seen.append(s.engine.inProgress) }
        #expect(!s.engine.inProgress)
        _ = s.run()
        #expect(seen == [true, true, true])
        #expect(!s.engine.inProgress)
    }

    @Test func limitsRejectNonsense() {
        #expect(BringForwardLimits.valid(BringForwardLimits()))
        var limits = BringForwardLimits()
        limits.maxWait = .milliseconds(301)
        #expect(!BringForwardLimits.valid(limits))
        limits = BringForwardLimits()
        limits.pollAXTimeout = 0.2
        #expect(!BringForwardLimits.valid(limits))
    }
}

/// An AX counter for a hung app: once armed, every call takes its whole timeout (fake clock).
final class HungCounter: AXWindowCounter {
    let inner: FakeAXCounter
    let clock: ManualReachClock
    var hungAfterStart = false
    private var calls = 0
    private(set) var timeouts: [Double] = []

    init(inner: FakeAXCounter, clock: ManualReachClock) {
        self.inner = inner
        self.clock = clock
    }

    func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int {
        calls += 1
        timeouts.append(timeout)
        if hungAfterStart && calls > 1 {
            clock.advance(by: .microseconds(Int64((timeout * 1_000_000).rounded())))
            throw .failed(-25204)
        }
        return try inner.axWindowCount(pid: pid, timeout: timeout)
    }
}
