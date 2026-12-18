import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F053 (contract docs/sprints/F053.md Rev 3 § 3.1): the bring step with `hold`. On `ok` the target stays in
/// front and a `HoldRecord` comes back; every other outcome restores at once (F052); `hold: false` is the
/// unchanged F052 path.
@Suite struct BringForwardHoldTests {
    typealias Scenario = BringForwardScenario

    @Test func okWithHoldDoesNotRestore() throws {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        let report = s.run(hold: true)
        #expect(report.outcome == .ok)
        let record = try #require(report.hold)
        #expect(record.agent == "agt_main" && record.actionID == "act_1")
        #expect(record.target.pid == Scenario.target && record.home.pid == Scenario.home)
        #expect(record.home.bundleID == "com.apple.Terminal" && record.target.launchDate == notesLaunch)
        #expect(s.activations(of: Scenario.home) == 0)
        #expect(s.activations(of: Scenario.target) == 1)
        #expect(report.span.focusChange && report.span.returnUs == 0 && report.span.restore == nil)
        #expect(s.front == Scenario.target)
        #expect(!s.engine.inProgress)
    }

    @Test func failureWithHoldStillRestoresAtOnce() {
        let s = Scenario()  // never reachable: the wait runs out
        let report = s.run(hold: true)
        #expect(report.outcome == .timedOut)
        #expect(report.hold == nil)
        #expect(report.span.restore == .restored)
        #expect(s.front == Scenario.home)
    }

    @Test func aStopMidWaitWithHoldRestoresAndHoldsNothing() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        s.timeline.at(.milliseconds(60)) { [unowned s] in s.stopped = true }
        let report = s.run(hold: true)
        #expect(report.outcome == .refused(.stopped) && report.hold == nil)
        #expect(s.front == Scenario.home)
    }

    @Test func anAbortMidWaitWithHoldRestoresAndHoldsNothing() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        s.timeline.at(.milliseconds(60)) { [unowned s] in s.engine.abort() }
        let report = s.run(hold: true)
        #expect(report.hold == nil && report.outcome == .refused(.stopped))
        #expect(s.front == Scenario.home)
        #expect(s.activations(of: Scenario.home) == 1)
    }

    @Test func f052PathUnchanged() {
        let plain = Scenario()
        plain.reachable(at: .milliseconds(145))
        let explicit = Scenario()
        explicit.reachable(at: .milliseconds(145))
        let before = plain.engine.run(
            BringForwardRequest(
                agent: "agt_main", actionID: "act_1", bundleID: notesID, pid: notesPID, waitMs: 300))
        let after = explicit.run(hold: false)
        #expect(before == after)
        #expect(after.hold == nil && after.outcome == .ok && after.span.restore == .restored)
        #expect(explicit.front == Scenario.home)
    }

    @Test func actsNotBusyDuringHold() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        var during: [Bool] = []
        s.timeline.at(.milliseconds(100)) { [unowned s] in during.append(s.engine.inProgress) }
        _ = s.run(hold: true)
        #expect(during == [true])  // the bring step itself is in progress
        #expect(!s.engine.inProgress)  // the hold is not
    }
}
