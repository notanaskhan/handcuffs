import Darwin
import Foundation
import HCClient
import HCStop

// hc-stop-check (F035 manual step, docs/sprints/F035.md "Manual check"): builds the real listen-only stop tap
// through StopTapMonitor and prints its health for a while. It holds no keys, has no ledger and posts nothing;
// Live is never on. Never run by `make test`.
//   hc-stop-check [seconds]     default 20, at most 600
// Prints `tap: <state>` whenever the state changes (polled every 0.5 s), `capabilities: [...]` at start, the
// refusal text whenever the tap isn't ok, and `stopped: double_esc (nothing is posted)` on the gesture.
// Exit codes: 0 ran to the end, 2 usage, 3 the tap could not be created (absent).

func usage() -> Never {
    fputs("usage: hc-stop-check [seconds]   (1...600, default 20)\n", stderr)
    exit(2)
}

setvbuf(stdout, nil, _IOLBF, 0)
let arguments = Array(CommandLine.arguments.dropFirst())
guard arguments.count <= 1 else { usage() }
let seconds = arguments.first.map { Int($0) ?? 0 } ?? 20
guard (1...600).contains(seconds) else { usage() }

let monitor = StopTapMonitor(
    backend: RealTapBackend(), latch: StopLatch(),
    onStop: { reason in print("stopped: \(reason.rawValue) (nothing is posted)") },
    endLive: {}, isLive: { false }, secureInput: { RealSecureInput.isOn() })
monitor.start()
print("capabilities: \(monitor.capabilities().map(\.rawValue))")

func report(_ health: StopTapHealth) {
    print("tap: \(health.wire.rawValue)")
    if let refusal = StopTapMonitor.refusal(for: health) { print("  \(refusal.message)") }
}

var last = monitor.health()
report(last)
if case .absent = last { exit(3) }
for _ in 0..<(seconds * 2) {
    Thread.sleep(forTimeInterval: 0.5)
    let now = monitor.health()
    if now != last {
        report(now)
        last = now
    }
}
exit(0)
