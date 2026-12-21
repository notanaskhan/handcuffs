import Foundation
import HCReach
import HCReachTestSupport
import Testing

/// fix-f053-activation D5: every bring step counts what each frontmost source answered (numbers only), so the
/// client's event log can tell "the request was dropped" from "the target came forward but every read failed"
/// (H3) — the case the batch B `hc run` span (failed, focus_change true) can't tell apart.
extension HCReachTests {
    @Test func readsCountWhatEachSourceAnswered() {
        let s = BringForwardScenario()
        s.reachable(at: .milliseconds(60))
        let report = s.run()
        let reads = report.span.reads
        #expect(reads.polls > 0)
        #expect(reads.targetYes > 0)  // the target answered for itself once it landed
        #expect(reads.homeYes > 0)  // home said "me" before the landing and after the restore
        #expect(reads.targetUnknown == 0 && reads.homeUnknown == 0 && reads.wideUnknown == 0)
    }

    @Test func unreadableFrontsAreCountedAsUnknown() {
        let s = BringForwardScenario()
        let fake = s.activator
        fake.onActivate = { _ in  // the reads fail from the activate call on (home was known before it)
            fake.perAppUnknown = true
            fake.systemWideUnknown = true
        }
        let report = s.run()
        let reads = report.span.reads
        #expect(reads.polls > 0)
        #expect(reads.targetUnknown == reads.polls && reads.homeUnknown == reads.polls)
        #expect(reads.wideUnknown == reads.polls)  // asked every time the per-app reads didn't settle it
        #expect(reads.targetYes == 0 && reads.homeYes == 0)
    }

    @Test func aDroppedRequestReadsHomeEveryTime() {
        let s = BringForwardScenario()
        s.activator.landing = [:]  // accepted, never lands (cooperative activation dropped it)
        let report = s.run()
        #expect(report.span.reads.targetYes == 0 && report.span.reads.homeYes == report.span.reads.polls)
        #expect(report.span.targetFrontUs == nil)
    }

    /// The hold path returns early (no restore, no settle), and still carries the per-source counts.
    @Test func aHoldCarriesItsReads() throws {
        let s = BringForwardScenario()
        s.reachable(at: .milliseconds(60))
        let report = s.run(hold: true)
        _ = try #require(report.hold)
        let reads = report.span.reads
        #expect(reads.polls > 0)
        #expect(reads.targetYes > 0 && reads.homeYes > 0)
    }
}
