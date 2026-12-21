import Foundation
import HCProtocol
import HCReach

// hc-bring-check (F052, ADR 0024): the manual check for bring-forward, run by the human in batches A and B.
// It only ever targets the self-made FixtureApp; no flag changes that. Dry-run by default: nothing is
// activated unless `--live` is given. Never run by `make test`. No signal handling (a run is < 1 s).
//
//   hc-bring-check                    reach code, home app, what a bring-forward would do (nothing activated)
//   hc-bring-check --live --probe     the activation probe: each rung forced on its own, 3 times each, with
//                                     home restored after every attempt; one line per attempt and a verdict
//   hc-bring-check --live [--runs N] [--trace]
//                                     N (1-5, default 1) full bring-forwards through the engine, 2 s apart,
//                                     wait_ms 1000 (so the Rev 7 Stage Manager cap of 800 ms can apply);
//                                     FixtureApp is re-resolved before each run; one line per run. Dev-only
//                                     `--trace` adds one line per poll (timestamps, reachableNow, onStage,
//                                     the three frontmost reads, window sizes); its extra reads slow each
//                                     poll a little. fix-f053-activation D5: `--queue` runs the engine on a
//                                     background queue with the main thread parked in dispatchMain(), the way
//                                     hc-client runs it; each run also prints its frontmost read counts.
//
// Exit codes: 0 done (any verdict or outcome), 2 usage, 3 Accessibility not granted, 4 FixtureApp not
// running, more than one instance, or a different instance between runs.

let fixtureID = "dev.hcfixture.FixtureApp"
let usage = "usage: hc-bring-check [--live --probe | --live [--runs N] [--trace] [--queue]]"

func fail(_ text: String, _ code: Int32) -> Never {
    FileHandle.standardError.write(Data((text + "\n").utf8))
    exit(code)
}

enum Mode {
    case dryRun
    case probe
    case runs(Int, trace: Bool, queue: Bool)
}

guard let mode = CheckArgs.parse(Array(CommandLine.arguments.dropFirst())) else { fail(usage, 2) }

let workspace = RealWorkspace()
let fixture = CheckFixture.resolve(workspace, fixtureID)
let clock = ContinuousClock()
let checkStart = clock.now
let reach: ReachResult
do {
    reach = try Reach.check(pid: fixture.pid, bundleID: fixtureID, workspace: workspace, ax: RealAXCounter())
} catch {
    fail("accessibility not granted to this terminal", 3)
}
let activator = RealActivator()
let home = activator.frontmost()
let homeID = home.flatMap { activator.facts(pid: $0)?.bundleID } ?? "unknown"
print("reach \(reach.code.rawValue) check_us=\(CheckFixture.micros(checkStart.duration(to: clock.now)))")
print("home \(home == fixture.pid ? "fixture app (already frontmost)" : homeID)")

switch mode {
case .dryRun:
    switch reach.code {
    case .offStage: print("would bring \(fixtureID) forward")
    case .ok: print("already reachable: no bring-forward needed")
    default: print("would refuse: \(reach.code.rawValue)")
    }
    print("dry run: nothing activated (--live --probe for the activation probe, --live --runs N for runs)")
case .probe:
    var limits = ProbeLimits()
    // fix-f053-activation: plus the probe-only ax_frontmost and workspace_open rungs
    limits.rungs = ProbeRung.allCases
    let probe = ActivationProbe(
        backend: activator, clock: clock, pause: { CheckFixture.sleep($0) }, limits: limits,
        extra: { rung, target, home in ProbeOnlyRungs.request(rung, target: target, home: home) })
    print(
        "probe: from_source, plain, ax_frontmost, workspace_open x3 each, about 30 s; "
            + "don't touch the keyboard or mouse")
    let run = probe.run(target: fixture.pid)
    for (index, attempt) in run.attempts.enumerated() {
        print(
            ActivationProbe<RealActivator, ContinuousClock>.line(
                attempt, index: index + 1, home: home ?? -1, target: fixture.pid))
    }
    print("verdict: \(run.verdict)")
case .runs(let count, let trace, let queue):
    let runAll = {
        let me = getpid()
        let tracer = CheckTrace(
            workspace: workspace, activator: activator, target: fixture.pid, home: home ?? -1)
        let engine = BringForward(
            workspace: workspace, ax: RealAXCounter(), activator: activator, clock: clock,
            pause: { CheckFixture.sleep($0) }, isStopped: { false }, isOwn: { pid, _ in pid == me },
            onPoll: trace ? { print(tracer.line($0)) } : nil)
        for index in 1...count {
            if index > 1 { CheckFixture.sleep(.seconds(2)) }
            CheckFixture.same(fixture, CheckFixture.resolve(workspace, fixtureID))
            let report = engine.run(
                BringForwardRequest(
                    agent: "agt_check", actionID: "check_\(index)", bundleID: fixtureID, pid: fixture.pid,
                    waitMs: 1000))
            let after = tracer.frontLabel()
            print(
                CheckFixture.line(
                    report, index: index, frontAfter: after, home: home ?? -1, target: fixture.pid))
            let r = report.span.reads
            print(
                "reads run=\(index) outcome=\(report.outcome.code) polls=\(r.polls) "
                    + "target=\(r.targetYes)/\(r.targetNo)/\(r.targetUnknown) "
                    + "home=\(r.homeYes)/\(r.homeNo)/\(r.homeUnknown) "
                    + "wide=T\(r.wideTarget)/H\(r.wideHome)/O\(r.wideOther)/?\(r.wideUnknown) "
                    + "thread=\(Thread.isMainThread ? "main" : "queue")")
        }
    }
    if queue {
        // The engine runs off main on purpose, like hc-client; main only parks in dispatchMain() below.
        let job = QueuedJob(run: runAll)
        DispatchQueue(label: "handcuffs.bring", qos: .userInitiated).async {
            job.run()
            exit(0)
        }
        dispatchMain()
    }
    runAll()
}
exit(0)

/// The --queue job, handed to the bring queue while main is parked (never run on two threads at once).
private struct QueuedJob: @unchecked Sendable {
    let run: () -> Void
}
