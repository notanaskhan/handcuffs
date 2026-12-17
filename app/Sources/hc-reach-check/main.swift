import Foundation
import HCClient
import HCProtocol
import HCReach

// hc-reach-check (F179, docs/sprints/F179.md § 10): the read-only batch B check for the pre-act reach rule.
// It never acts, activates, raises or moves anything and reads no window titles. Never run by `make test`.
//
//   hc-reach-check <bundle id> [--repeat N]   one line per check (N 1-200, default 1):
//     code=<reach code> evidence=<stage evidence windows> stage_manager=<on|off|unknown> displays=<n>
//     language=<code|null> sandboxed=<true|false|unknown> us=<check µs> thumbs=<w×h@x,y …>
// (Screen Recording stays off for batch B: check it in System Settings; capture APIs live only in HCCapture.)
//
// `thumbs` lists the app's on-screen layer-0 window bounds as the window server reports them (numbers only),
// so the batch can record thumbnail sizes (R6). Exit codes: 0 done, 2 usage, 3 Accessibility not granted,
// 4 not running or more than one instance.

let usage = "usage: hc-reach-check <bundle id> [--repeat N]"

func fail(_ text: String, _ code: Int32) -> Never {
    FileHandle.standardError.write(Data((text + "\n").utf8))
    exit(code)
}

var args = Array(CommandLine.arguments.dropFirst())
guard let bundleID = args.first, !bundleID.hasPrefix("-"), bundleID.count <= 255 else { fail(usage, 2) }
args.removeFirst()
var repeats = 1
if args.count == 2, args[0] == "--repeat", let n = Int(args[1]), (1...200).contains(n) {
    repeats = n
} else if !args.isEmpty {
    fail(usage, 2)
}

let workspace = RealWorkspace()
let instances = workspace.runningApps(bundleID: bundleID)
guard instances.count == 1, let app = instances.first else { fail("not running, or several instances", 4) }
let sandboxed =
    app.bundlePath.flatMap { RealLanguageFacts().sandboxed(bundlePath: $0) }.map(String.init) ?? "unknown"
let language =
    AppLanguage.resolve(
        app: app, electron: ElectronDetect.isElectron(bundlePath: app.bundlePath, fs: RealBundleFS()),
        facts: RealLanguageFacts()) ?? "null"

for _ in 0..<repeats {
    let start = DispatchTime.now().uptimeNanoseconds
    let result: ReachResult
    do {
        result = try Reach.check(pid: app.pid, bundleID: bundleID, workspace: workspace, ax: RealAXCounter())
    } catch {
        fail("Accessibility is not granted to the app running this check", 3)
    }
    let micros = (DispatchTime.now().uptimeNanoseconds - start) / 1_000
    let windows = workspace.windows(pid: app.pid) ?? []
    let displays = workspace.displays() ?? []
    let evidence = Reach.stageEvidence(windows: windows, pid: app.pid, displays: displays)
    let thumbs = windows.filter { $0.ownerPID == app.pid && $0.layer == 0 && $0.onScreen }
        .map { "\($0.bounds.w)x\($0.bounds.h)@\($0.bounds.x),\($0.bounds.y)" }.joined(separator: " ")
    let stage = workspace.stageManagerActive().map { $0 ? "on" : "off" } ?? "unknown"
    print(
        "code=\(result.code.rawValue) evidence=\(evidence.count) stage_manager=\(stage) displays=\(displays.count)"
            + " language=\(language) sandboxed=\(sandboxed) us=\(micros) thumbs=\(thumbs)")
}
