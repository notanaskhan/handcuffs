import AppKit
import Foundation
import HCAccess
import HCClient
import HCProtocol
import HCReach

// F065 manual check (contract "Manual check" and Rev 2): runs the real detect → walk → probe → release path
// against the self-made ElectronLike fixture only. Dry-run by default (classifies, writes nothing);
// `--write` lets the probe set AXManualAccessibility on the fixture. Never prompts for Accessibility.
// Prints numbers and codes only. The crash record goes to a fresh temp dir, removed at the end.
// Usage: hc-ax-probe-check [--write]
// No Ctrl-C handler, on purpose (security review LOW 4, ADR 0017): the tool only ever writes to the
// self-made ElectronLike fixture, whose flag ends when the fixture quits (the procedure's last step), and
// installing a signal disposition here would need a second exception to F033's signal guardrail.

let fixtureBundleID = "dev.hcfixture.ElectronLike"
let agent = "agt_probe_check"

let arguments = Array(CommandLine.arguments.dropFirst())
guard arguments.allSatisfy({ $0 == "--write" }) else {
    FileHandle.standardError.write(Data("usage: hc-ax-probe-check [--write]\n".utf8))
    exit(2)
}
let write = arguments.contains("--write")

/// Prints every write's code; passes it through to the real backend.
struct LoggingFlagBackend: AXFlagBackend {
    let inner: RealAXFlagBackend
    func isTrusted() -> Bool { inner.isTrusted() }
    func set(_ flag: AXAppFlag, pid: Int32, on: Bool) -> AXFlagResult {
        let result = inner.set(flag, pid: pid, on: on)
        print("write \(flag.rawValue) \(on ? "true" : "false") -> \(result)")
        return result
    }
    func isOn(_ flag: AXAppFlag, pid: Int32) -> Bool { inner.isOn(flag, pid: pid) }
}

let backend = LoggingFlagBackend(inner: RealAXFlagBackend())
guard backend.isTrusted() else {
    print("not trusted")
    exit(3)
}
let running = NSRunningApplication.runningApplications(withBundleIdentifier: fixtureBundleID)
    .filter { !$0.isTerminated }
guard running.count == 1, let target = running.first else {
    print(running.isEmpty ? "fixture app not running" : "more than one fixture app running")
    exit(4)
}

var template = Array("/tmp/hc-ax-probe.XXXXXX".utf8CString)
guard let made = mkdtemp(&template) else { exit(5) }
let directory = String(cString: made)
chmod(directory, 0o700)

let workspace = RealWorkspace()
let identity = WorkspaceIdentity(workspace)
let clock = ContinuousClock()
let origin = clock.now
let now: @Sendable () -> Duration = { origin.duration(to: clock.now) }
let store = HeldInputStore(directory: directory)
let lease = AXFlagLease(
    backend: backend,
    records: AXFlagJournal(store: store, writer: HeldInputContents.Writer(pid: getpid(), startMs: 0)),
    identity: { identity.identity($0) }, now: now, isStopped: { false })
let probe = ElectronProbe(
    lease: lease, backend: backend, fs: RealBundleFS(),
    appFacts: { [identity] in identity.workspace.runningApp(pid: $0) },
    own: OwnApps.current(), now: now, newSetsOff: !write)
let service = ObserveService(
    workspace: workspace, counter: RealAXCounter(), backend: RealAXBackend(), clock: clock, send: { _ in },
    terminate: { _ in }, probe: probe)

let json =
    "{\"agent\":\"\(agent)\",\"body\":{\"app\":{\"bundle_id\":\"\(fixtureBundleID)\",\"pid\":\(target.processIdentifier)},"
    + "\"budget_ms\":250,\"find\":null,\"private_app\":null,\"step\":false},\"id\":\"msg_0001probecheck\","
    + "\"ts_ns\":1,\"type\":\"observe\",\"v\":1}"
guard case .observe(let body) = try HCMessage.decode(line: Data(json.utf8)).body else { exit(5) }

func seconds(_ duration: Duration) -> Double {
    Double(duration.components.seconds) + Double(duration.components.attoseconds) / 1e18
}

print("mode \(write ? "write" : "dry-run")")
// The probe's 2.5 s / 6.0 s count from the set inside the first observe, so the later observes are timed
// from the end of that one (batch A: timing them from the tool's start sampled too early on a busy machine).
let samples = ProbeCheckSampler.run(
    now: now, sleep: { Thread.sleep(forTimeInterval: seconds($0)) },
    observe: { service.queue.sync { service.observe(body, agent: agent) } })
for sample in samples {
    let time = seconds(sample.offset)
    let since = String(format: "%.3f", seconds(sample.sinceFirst))
    guard case .observed(let observation) = sample.result else {
        print("t=\(time) since_first \(since) not observed")
        continue
    }
    print(
        "t=\(time) since_first \(since) reach \(observation.reach.rawValue) rows \(observation.elements.count) "
            + "capability \(observation.capability.rawValue) walk_us \(observation.walkUs) "
            + "truncated \(observation.truncated)")
}
print("held \(lease.heldKeys.count) kept \(lease.keptKeys.count)")
lease.releaseAll(.manual)
print("after release: held \(lease.heldKeys.count) kept \(lease.keptKeys.count)")
try? FileManager.default.removeItem(atPath: directory)
