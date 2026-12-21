import CoreGraphics
import Foundation
import HCOverlay
import HCProtocol
import Testing

/// F069 test support: source paths for the static scans, a recording shell, a recording renderer and a
/// manual "main queue". Nothing here creates an application, runs a loop or shows a window.
enum OverlayPaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let app = tests.deletingLastPathComponent().deletingLastPathComponent()
    static let allSources = app.appendingPathComponent("Sources")
    static let allTests = app.appendingPathComponent("Tests")
    static let sources = allSources.appendingPathComponent("HCOverlay")

    static func swiftFiles(in dir: URL) -> [URL] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir.path)) ?? []
        return names.filter { $0.hasSuffix(".swift") }.sorted().map { dir.appendingPathComponent($0) }
    }

    static func read(_ url: URL) -> String { (try? String(contentsOf: url, encoding: .utf8)) ?? "" }

    /// Source without `//` comments, so docs may name what the code never does.
    static func code(_ url: URL) -> String {
        read(url).split(separator: "\n", omittingEmptySubsequences: false)
            .map { line in line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line) }
            .joined(separator: "\n")
    }

    /// (relative path, code) for each Swift file under the given source directories.
    static func tree(_ dirs: [String]) -> [(path: String, code: String)] {
        dirs.flatMap { dir in
            swiftFiles(in: allSources.appendingPathComponent(dir)).map {
                ("\(dir)/\($0.lastPathComponent)", code($0))
            }
        }
    }
}

/// Whether a window-server session exists (tests that construct an NSPanel need one; they skip visibly
/// without it, R2.16).
enum WindowServer {
    static var available: Bool { CGSessionCopyCurrentDictionary() != nil }
}

final class Calls: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String] = []

    func add(_ item: String) { lock.withLock { items.append(item) } }
    var values: [String] { lock.withLock { items } }
}

final class FakeShell: AppShell, @unchecked Sendable {
    let calls = Calls()
    var session = true
    var policyAccepted = true
    private let lock = NSLock()
    private var options: ProcessInfo.ActivityOptions?
    private(set) var onQuit: (@Sendable () -> Void)?

    var activityOptions: ProcessInfo.ActivityOptions? { lock.withLock { options } }

    func hasWindowServerSession() -> Bool {
        calls.add("session")
        return session
    }

    func becomeAccessory(onQuit: @escaping @Sendable () -> Void) -> Bool {
        calls.add("accessory")
        self.onQuit = onQuit
        return policyAccepted
    }

    func beginActivity(options: ProcessInfo.ActivityOptions, reason: String) -> any NSObjectProtocol {
        calls.add("activity")
        lock.withLock { self.options = options }
        return NSObject()
    }

    func run() -> Never { fatalError("tests never run the AppKit loop") }
    func parkWithoutAppKit() -> Never { fatalError("tests never park") }
}

final class RecordingRenderer: OverlayRenderer, @unchecked Sendable {
    private let lock = NSLock()
    private var batches: [[OverlayCommand]] = []

    func apply(_ commands: [OverlayCommand]) { lock.withLock { batches.append(commands) } }
    var drawn: [[OverlayCommand]] { lock.withLock { batches } }
    var all: [OverlayCommand] { drawn.flatMap { $0 } }
}

/// Stands in for `DispatchQueue.main.async`: closures wait until the test runs them.
final class ManualMain: @unchecked Sendable {
    private let lock = NSLock()
    private var queued: [@Sendable () -> Void] = []

    var schedule: @Sendable (@escaping @Sendable () -> Void) -> Void {
        { work in self.lock.withLock { self.queued.append(work) } }
    }

    var count: Int { lock.withLock { queued.count } }

    func drain() {
        let work = lock.withLock {
            defer { queued = [] }
            return queued
        }
        for item in work { item() }
    }
}

struct HostRig {
    let shell = FakeShell()
    let renderer = RecordingRenderer()
    let main = ManualMain()
    let logs = Calls()
    let host: OverlayHost

    init(start: Bool = true) {
        let renderer = renderer
        let logs = logs
        host = OverlayHost(
            shell: shell, makeRenderer: { renderer }, schedule: main.schedule, log: { logs.add($0) })
        if start {
            let prepared = host.prepare(environment: [:], onQuit: {})
            #expect(prepared)
        }
    }
}

func overlayMessage(agent: String, cursor: (Int, Int)?, colour: String = "#5b8def") throws -> HCMessage {
    let point = cursor.map { "{\"x\":\($0.0),\"y\":\($0.1)}" } ?? "null"
    let line = """
        {"agent":"\(agent)","body":{"avatar":null,"colour":"\(colour)","cursor":\(point),"notice":null},\
        "id":"msg_0033overlay","ts_ns":1,"type":"overlay","v":1}
        """
    return try HCMessage.decode(line: Data(line.utf8))
}

/// The wire Point (its memberwise init is internal to HCProtocol).
func point(_ x: Int, _ y: Int) -> Point {
    try! JSONDecoder().decode(Point.self, from: Data("{\"x\":\(x),\"y\":\(y)}".utf8))
}
