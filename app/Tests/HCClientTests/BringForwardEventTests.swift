import Foundation
import HCProtocol
import HCReach
import Testing

@testable import HCClient

/// fix-f053-activation D5: one `bring_forward` line in client-events.jsonl per engine run, closed codes and
/// numbers only (no pid, bundle id, title or text), so a live `hc run` failure can be read afterwards: did the
/// request return, did the target ever answer "me", were the reads unknown, what did the restore do.
@Suite struct BringForwardEventTests {
    static func span() -> BringForwardSpan {
        var span = BringForwardSpan(
            agent: "agt_cli", actionID: "act_1", targetBundleID: "dev.hcfixture.FixtureApp")
        span.homeBundleID = "com.apple.TextEdit"
        span.focusChange = true
        span.rung = .plain
        span.activateUs = 900
        span.restore = .failed
        span.returnUs = 210_000
        span.totalUs = 2_100_000
        span.reads.polls = 40
        span.reads.targetUnknown = 40
        span.reads.homeUnknown = 40
        span.reads.wideUnknown = 40
        return span
    }

    @Test func oneLineOfCodesAndNumbersOnly() throws {
        let line = ClientEventLog.bringLine(
            BringForwardReport(outcome: .failed(.homeNotRestored), span: Self.span()), tsNs: 7)
        #expect(line.hasSuffix("\n") && line.split(separator: "\n").count == 1)
        let object = try #require(try JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any])
        #expect(
            Set(object.keys) == [
                "v", "ts_ns", "event", "outcome", "rung", "activate_us", "target_front_us", "reach_us",
                "restore",
                "return_us", "total_us", "stage_extended", "polls", "target_yes", "target_no",
                "target_unknown",
                "home_yes", "home_no", "home_unknown", "wide_target", "wide_home", "wide_other",
                "wide_unknown", "in_place", "repairs",
            ])
        #expect(object["in_place"] as? Bool == false && (object["repairs"] as? [String]) == [])
        #expect(object["event"] as? String == "bring_forward")
        #expect(object["outcome"] as? String == "failed_home_not_restored")
        #expect(object["rung"] as? String == "plain" && object["restore"] as? String == "failed")
        #expect(object["target_unknown"] as? Int == 40 && object["wide_unknown"] as? Int == 40)
        #expect(object["target_front_us"] is NSNull)
        for banned in ["FixtureApp", "TextEdit", "agt_cli", "act_1"] { #expect(!line.contains(banned)) }
    }

    /// reach-any: the window steps are logged as closed names, in order.
    @Test func windowStepsAreClosedNames() throws {
        var span = Self.span()
        span.repairs = [.unhide, .reopen]
        span.inPlace = true
        let line = ClientEventLog.bringLine(BringForwardReport(outcome: .ok, span: span), tsNs: 7)
        let object = try #require(try JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any])
        #expect(object["repairs"] as? [String] == ["unhide", "reopen"])
        #expect(object["in_place"] as? Bool == true)
    }

    @Test(arguments: [
        (BringForwardOutcome.ok, "ok"), (.alreadyReachable, "already_reachable"), (.timedOut, "timed_out"),
        (.failed(.activationDenied), "failed_activation_denied"), (.refused(.stopped), "refused_stopped"),
    ])
    func outcomesAreClosedCodes(outcome: BringForwardOutcome, code: String) throws {
        let line = ClientEventLog.bringLine(BringForwardReport(outcome: outcome, span: Self.span()), tsNs: 1)
        let object = try #require(try JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any])
        #expect(object["outcome"] as? String == code)
    }

    @Test func theServiceReportsEachEngineRunOnce() throws {
        let rig = BringRig()
        #expect(rig.reply(try bringMessage())?.status == .ok)
        #expect(rig.reports.count == 1)
        let refused = BringRig(armed: false)
        _ = refused.reply(try bringMessage())
        #expect(refused.reports.isEmpty)  // refused before the engine: nothing ran, nothing to report
    }

    /// A run the task fence ends (F185 `replaced`) still ran the engine, so it's still reported once: the
    /// report hook comes before the fence re-check.
    @Test func aRunTheFenceEndsIsStillReportedOnce() throws {
        let fence = TaskFence()
        let rig = BringRig(runner: FakeRunner.holding(agent: "agt_main"), fence: fence)
        rig.runner.duringRun = { _ = fence.raise(agent: "agt_main", seq: 1) }  // the cancel lands mid-run
        let done = rig.reply(try bringMessage(agent: "agt_main", taskSeq: 1))
        #expect(done?.status == .refused && done?.reason == .replaced)
        #expect(rig.reports.count == 1)
    }
}
