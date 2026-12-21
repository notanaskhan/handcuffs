import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F185 (ADR 0051, build note of the Rev 2.1 approval): a per-request stop (`run(_:cancelled:)`, the task
/// fence). A cancel mid-wait ends the run at the very next poll, exactly like the stop latch (restored, no hold),
/// and never marks the engine stopped: the next run works.
@Suite struct BringForwardCancelTests {
    typealias Scenario = BringForwardScenario

    final class Flag: @unchecked Sendable {
        private let lock = NSLock()
        private var value = false
        var on: Bool {
            get { lock.withLock { value } }
            set { lock.withLock { value = newValue } }
        }
    }

    final class Polls: @unchecked Sendable {
        private let lock = NSLock()
        private var seen: [BringForwardPoll] = []
        func add(_ poll: BringForwardPoll) { lock.withLock { seen.append(poll) } }
        var all: [BringForwardPoll] { lock.withLock { seen } }
    }

    static func request(hold: Bool = true, waitMs: Int = 2000) -> BringForwardRequest {
        BringForwardRequest(
            agent: "agt_main", actionID: "act_1", bundleID: notesID, pid: notesPID, waitMs: waitMs, hold: hold
        )
    }

    @Test func aCancelMidWaitEndsTheRunAtTheNextPollAndHoldsNothing() throws {
        let s = Scenario()
        s.reachable(at: .milliseconds(280))  // would be reached (and held) much later
        let flag = Flag()
        let polls = Polls()
        let engine = BringForward(
            workspace: s.workspace, ax: s.ax, activator: s.activator, clock: s.clock,
            pause: { [timeline = s.timeline] in timeline.pause($0) }, isStopped: { false },
            isOwn: { _, _ in false }, onPoll: { polls.add($0) }, limits: s.limits)
        s.timeline.at(.milliseconds(60)) { flag.on = true }
        let report = engine.run(Self.request(), cancelled: { flag.on })
        #expect(report.outcome == .refused(.stopped))
        #expect(report.hold == nil)
        #expect(s.front == Scenario.home)  // restored at once
        // The step ended through the fence at its first poll after the cancel: one poll interval (5 ms) past
        // the 60 ms mark, far below the 300 ms wait (never a timeout).
        let last = try #require(polls.all.last)
        #expect(last.reach == nil)  // the poll stopped before the reach check
        #expect(last.elapsedUs <= 65_000)
        #expect(polls.all.filter { $0.elapsedUs > 65_000 }.isEmpty)
    }

    @Test func aCancelBeforeTheActivateCallRefusesWithNoFocusChange() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        let report = s.engine.run(Self.request(), cancelled: { true })
        #expect(report.outcome == .refused(.stopped))
        #expect(s.activations(of: Scenario.target) == 0)
        #expect(!report.span.focusChange)
    }

    @Test func aCancelledRunNeverStopsTheNextOne() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        _ = s.engine.run(Self.request(), cancelled: { true })
        let next = s.engine.run(Self.request(), cancelled: { false })
        #expect(next.outcome == .ok)
        #expect(next.hold != nil)
    }

    @Test func thePlainRunIgnoresNoStop() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        s.timeline.at(.milliseconds(60)) { [unowned s] in s.stopped = true }
        let report = s.engine.run(Self.request(), cancelled: { false })
        #expect(report.outcome == .refused(.stopped) && report.hold == nil)
    }
}
