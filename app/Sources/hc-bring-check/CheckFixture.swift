import Foundation
import HCReach

/// hc-bring-check helpers: resolving the one FixtureApp instance, sleeping, and the per-run line.
enum CheckFixture {
    /// Exactly one live FixtureApp, else exit 4.
    static func resolve(_ workspace: RealWorkspace, _ bundleID: String) -> RunningApp {
        let instances = workspace.runningApps(bundleID: bundleID)
        guard !instances.isEmpty else { fail("fixture app not running", 4) }
        guard instances.count == 1, let only = instances.first else {
            fail("more than one fixture app running", 4)
        }
        return only
    }

    /// The same process as at the start (pid and launch date), else exit 4.
    static func same(_ first: RunningApp, _ now: RunningApp) {
        guard first.pid == now.pid, first.launchDate == now.launchDate else {
            fail("the fixture app changed between runs", 4)
        }
    }

    static func sleep(_ duration: Duration) {
        Thread.sleep(
            forTimeInterval: Double(duration.components.seconds) + Double(duration.components.attoseconds)
                / 1e18)
    }

    static func micros(_ duration: Duration) -> Int64 {
        duration.components.seconds * 1_000_000 + duration.components.attoseconds / 1_000_000_000_000
    }

    /// One line per run: numbers and H/T/O labels only, never names or titles.
    static func line(_ report: BringForwardReport, index: Int, frontAfter: Int32?, home: Int32, target: Int32)
        -> String
    {
        let span = report.span
        func us(_ value: Int64?) -> String { value.map(String.init) ?? "-" }
        let front = FrontmostReport(ax: frontAfter, workspace: nil, window: nil).describe(
            home: home, target: target)
        return "run n=\(index) outcome=\(outcome(report.outcome)) rung=\(span.rung?.rawValue ?? "-") "
            + "restore=\(span.restore?.rawValue ?? "-") check_us=\(span.checkUs) "
            + "target_front_us=\(us(span.targetFrontUs)) reach_us=\(us(span.reachUs)) "
            + "return_us=\(us(span.returnUs)) total_us=\(span.totalUs) settle_us=\(span.settleUs) "
            + "front_after=\(front.split(separator: " ").first.map(String.init) ?? "-")"
    }

    static func outcome(_ outcome: BringForwardOutcome) -> String {
        switch outcome {
        case .ok: "ok"
        case .alreadyReachable: "already_reachable"
        case .timedOut: "timed_out"
        case .failed(let failure): "failed(\(failure.rawValue))"
        case .refused(.unreachable(let code)): "refused(unreachable \(code.rawValue))"
        case .refused(let refusal): "refused(\(refusal))"
        }
    }
}
