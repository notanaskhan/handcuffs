import Foundation
import HCProtocol
import HCReach

// hc-bring-check (F052, ADR 0024): the manual check for bring-forward, run by the human in batch A. It only
// ever targets the self-made FixtureApp; no flag changes that. Dry-run by default: nothing is activated
// unless `--live` is given. Never run by `make test`.
//
//   hc-bring-check                  reach code, home app, what a bring-forward would do (nothing activated)
//   hc-bring-check --live --probe   the activation probe: each rung forced on its own, 3 times each, with
//                                   home restored after every attempt; prints one line per attempt and a
//                                   verdict
//
// Exit codes: 0 done (any verdict), 2 usage, 3 Accessibility not granted, 4 FixtureApp not running or more
// than one instance (or it changed between runs).

let fixtureID = "dev.hcfixture.FixtureApp"
let usage = "usage: hc-bring-check [--live --probe]\n"

func fail(_ text: String, _ code: Int32) -> Never {
    FileHandle.standardError.write(Data((text + "\n").utf8))
    exit(code)
}

let args = Array(CommandLine.arguments.dropFirst())
let live: Bool
switch args {
case []: live = false
case ["--live", "--probe"], ["--probe", "--live"]: live = true
default: fail(usage.trimmingCharacters(in: .newlines), 2)
}

let workspace = RealWorkspace()
let instances = workspace.runningApps(bundleID: fixtureID)
guard !instances.isEmpty else { fail("fixture app not running", 4) }
guard instances.count == 1, let fixture = instances.first else {
    fail("more than one fixture app running", 4)
}

let clock = ContinuousClock()
let checkStart = clock.now
let reach: ReachResult
do {
    reach = try Reach.check(pid: fixture.pid, bundleID: fixtureID, workspace: workspace, ax: RealAXCounter())
} catch {
    fail("accessibility not granted to this terminal", 3)
}
let checkElapsed = checkStart.duration(to: clock.now)
let checkUs =
    checkElapsed.components.seconds * 1_000_000 + checkElapsed.components.attoseconds / 1_000_000_000_000

let activator = RealActivator()
let home = activator.frontmost()
let homeID = home.flatMap { activator.facts(pid: $0)?.bundleID } ?? "unknown"
print("reach \(reach.code.rawValue) check_us=\(checkUs)")
print("home \(home == fixture.pid ? "fixture app (already frontmost)" : homeID)")

guard live else {
    if reach.code == .offStage {
        print("would bring \(fixtureID) forward")
    } else if reach.code == .ok {
        print("already reachable: no bring-forward needed")
    } else {
        print("would refuse: \(reach.code.rawValue)")
    }
    print("dry run: nothing activated (use --live --probe for the activation probe)")
    exit(0)
}

let probe = ActivationProbe(
    backend: activator, clock: clock, pause: { Thread.sleep(forTimeInterval: $0.seconds) })
print("probe: from_source x3 then plain x3, about 15 s; don't touch the keyboard or mouse")
let run = probe.run(target: fixture.pid)
let homePID = home ?? -1
for (index, attempt) in run.attempts.enumerated() {
    print(
        ActivationProbe<RealActivator, ContinuousClock>.line(
            attempt, index: index + 1, home: homePID, target: fixture.pid))
}
print("verdict: \(run.verdict)")
exit(0)

extension Duration {
    var seconds: Double {
        Double(components.seconds) + Double(components.attoseconds) / 1e18
    }
}
