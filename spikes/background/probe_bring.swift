// Spike (throwaway): how long does a "bring forward" take, and how long does
// the app stay reachable afterwards? Activates App with `open -a`, waits until
// AX exposes a window titled with the marker, returns focus to the app that was
// frontmost, then re-checks reachability at intervals. Posts no input.
// Run: swift spikes/background/probe_bring.swift App [OtherApp ...]
// OtherApps (optional) are brought forward afterwards, one by one, to see when
// App drops off the stage.

import AppKit
import ApplicationServices

let marker = "handcuffs-spike"

func ms(since t0: DispatchTime) -> Double {
    Double(DispatchTime.now().uptimeNanoseconds - t0.uptimeNanoseconds) / 1e6
}
// Open by bundle id: some apps' display names don't resolve with `open -a`.
func open(_ app: String) {
    let id = NSWorkspace.shared.runningApplications.first { $0.localizedName == app }?.bundleIdentifier
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    p.arguments = id.map { ["-b", $0] } ?? ["-a", app]
    try? p.run(); p.waitUntilExit()
}
func frontmost() -> String { NSWorkspace.shared.frontmostApplication?.localizedName ?? "?" }
func reachable(_ name: String) -> Bool {
    guard let app = NSWorkspace.shared.runningApplications.first(where: { $0.localizedName == name }) else { return false }
    let ax = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(ax, 0.5)
    var v: CFTypeRef?
    guard AXUIElementCopyAttributeValue(ax, kAXWindowsAttribute as CFString, &v) == .success,
          let wins = v as? [AXUIElement] else { return false }
    return wins.contains { w in
        var t: CFTypeRef?
        AXUIElementCopyAttributeValue(w, kAXTitleAttribute as CFString, &t)
        return (t as? String)?.contains(marker) == true
    }
}
func waitUntil(timeout: Double, _ cond: () -> Bool) -> Double? {
    let t0 = DispatchTime.now()
    while ms(since: t0) < timeout * 1000 {
        if cond() { return ms(since: t0) }
        Thread.sleep(forTimeInterval: 0.01)
    }
    return nil
}

let args = Array(CommandLine.arguments.dropFirst())
guard let target = args.first else { print("usage: probe_bring.swift App [OtherApp ...]"); exit(64) }
guard AXIsProcessTrusted() else { print("NOT TRUSTED"); exit(2) }
let home = frontmost()
print("home app: \(home)  target reachable before: \(reachable(target))")

let t0 = DispatchTime.now()
open(target)
let up = waitUntil(timeout: 5) { reachable(target) }
let reachMs = ms(since: t0)
open(home)
let back = waitUntil(timeout: 5) { frontmost() == home }
let upText = up == nil ? "TIMEOUT" : String(format: "%.0f", reachMs)
let backText = back.map { String(format: "%.0f", $0) } ?? "TIMEOUT"
print("bring forward: reachable after \(upText) ms; focus back home after \(backText) ms more; "
      + String(format: "total %.0f ms", ms(since: t0)))

var checks: [String] = []
var last = 0.0
for s in [0.5, 2, 5, 15, 30] {
    Thread.sleep(forTimeInterval: s - last); last = s
    checks.append("\(s)s=\(reachable(target) ? "yes" : "NO")")
}
print("reachable after returning home: " + checks.joined(separator: " "))

for (i, other) in args.dropFirst().enumerated() {
    open(other); _ = waitUntil(timeout: 5) { frontmost() == other }
    open(home); _ = waitUntil(timeout: 5) { frontmost() == home }
    Thread.sleep(forTimeInterval: 0.5)
    print("after bringing forward \(i + 1) other app(s) (\(other)): target reachable \(reachable(target) ? "yes" : "NO")")
}
print("frontmost at end: \(frontmost())")
