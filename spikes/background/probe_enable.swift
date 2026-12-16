// Spike (throwaway): ask Electron/Chromium apps to build their accessibility tree.
// Sets AXManualAccessibility=true on each named app (falls back to
// AXEnhancedUserInterface if unsupported) and prints the AX result code plus
// the app's memory before/after. Posts no input, reads no content.
// Run: swift spikes/background/probe_enable.swift AppName [AppName ...]
// then re-run probe_read.swift to measure the tree.

import AppKit
import ApplicationServices

func rssMB(_ pid: pid_t) -> Double {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/ps")
    p.arguments = ["-o", "rss=", "-p", "\(pid)"]
    let out = Pipe()
    p.standardOutput = out
    try? p.run(); p.waitUntilExit()
    let s = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
    return (Double(s.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0) / 1024
}

guard AXIsProcessTrusted() else { print("NOT TRUSTED"); exit(2) }
let wanted = Set(CommandLine.arguments.dropFirst())
for app in NSWorkspace.shared.runningApplications where wanted.contains(app.localizedName ?? "") {
    let pid = app.processIdentifier
    let ax = AXUIElementCreateApplication(pid)
    let before = rssMB(pid)
    var err = AXUIElementSetAttributeValue(ax, "AXManualAccessibility" as CFString, kCFBooleanTrue)
    var used = "AXManualAccessibility"
    if err != .success {
        err = AXUIElementSetAttributeValue(ax, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
        used = "AXEnhancedUserInterface"
    }
    Thread.sleep(forTimeInterval: 2.0) // give Chromium time to build the tree
    print("\(app.localizedName ?? "?"): \(used) -> \(err.rawValue)  main-process RSS \(Int(before)) MB -> \(Int(rssMB(pid))) MB")
}
