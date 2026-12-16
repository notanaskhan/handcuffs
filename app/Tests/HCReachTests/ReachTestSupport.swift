import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// Every F026 test lives in this suite (extended across files), so `swift test --filter HCReachTests`
/// runs them all. Fakes only: no AX, no window server, no TCC.
@Suite struct HCReachTests {}

/// Paths found from this file, so tests need no bundle or working directory.
enum ReachPaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let app = tests.deletingLastPathComponent().deletingLastPathComponent()
    static let sources = app.appendingPathComponent("Sources/HCReach")
    static let support = app.appendingPathComponent("Sources/HCReachTestSupport")

    static func swiftFiles(in dir: URL) throws -> [URL] {
        try FileManager.default.contentsOfDirectory(atPath: dir.path)
            .filter { $0.hasSuffix(".swift") }.sorted().map { dir.appendingPathComponent($0) }
    }

    static func read(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }
}

let notesID = "com.apple.Notes"
let notesPID: Int32 = 501

func notesApp(pid: Int32 = notesPID, bundleID: String? = notesID) -> RunningApp {
    RunningApp(pid: pid, bundleID: bundleID, name: "Notes")
}

func window(
    pid: Int32 = notesPID, onScreen: Bool, layer: Int = 0, minimized: Bool? = nil, fullscreen: Bool? = nil
) -> WindowFacts {
    WindowFacts(
        ownerPID: pid, onScreen: onScreen, layer: layer, bounds: Rect(x: 10, y: 20, w: 800, h: 600),
        minimized: minimized, fullscreen: fullscreen)
}

/// A workspace with Notes running and the given windows.
func workspace(_ windows: [WindowFacts], stageManager: Bool? = false) -> FakeWorkspace {
    FakeWorkspace(apps: [notesApp()], windows: windows, stageManager: stageManager)
}

func check(
    _ workspace: FakeWorkspace, _ ax: FakeAXCounter, pid: Int32? = notesPID, bundleID: String = notesID
) throws -> ReachResult {
    try Reach.check(pid: pid, bundleID: bundleID, workspace: workspace, ax: ax)
}

func code(_ workspace: FakeWorkspace, ax count: Int, pid: Int32? = notesPID) throws -> ReachCode {
    try check(workspace, FakeAXCounter(count: count), pid: pid).code
}
