import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// Every F032 ledger test lives in this suite (extended across files), so `swift test --filter
/// HCInputTests` runs them all. Fakes only: no CGEvent is built or posted, no TCC.
/// Serialized: some tests block threads on semaphores (see HCStopTests).
@Suite(.serialized) struct HCInputTests {}

/// Paths found from this file, so tests need no bundle or working directory.
enum InputPaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let allTests = tests.deletingLastPathComponent()
    static let app = allTests.deletingLastPathComponent()
    static let allSources = app.appendingPathComponent("Sources")
    static let sources = allSources.appendingPathComponent("HCInput")
    static let support = allSources.appendingPathComponent("HCInputTestSupport")

    static func swiftFiles(in dir: URL) throws -> [URL] {
        try FileManager.default.contentsOfDirectory(atPath: dir.path)
            .filter { $0.hasSuffix(".swift") }.sorted().map { dir.appendingPathComponent($0) }
    }

    /// Every Swift file under each subdirectory of `root`, as (subdirectory, file).
    static func tree(_ root: URL) throws -> [(dir: String, file: URL)] {
        try FileManager.default.contentsOfDirectory(atPath: root.path).sorted().flatMap { dir in
            ((try? swiftFiles(in: root.appendingPathComponent(dir))) ?? []).map { (dir, $0) }
        }
    }

    static func read(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }

    /// Source with `//` comments removed, so docstrings may describe what the code never does.
    static func code(_ url: URL) throws -> String {
        try read(url).split(separator: "\n", omittingEmptySubsequences: false)
            .map { line in line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line) }
            .joined(separator: "\n")
    }
}

let pidA: Int32 = 4242
let pidB: Int32 = 5151
let agent = "agt_cli"
/// F064: the start every pid reads in ledgers built with `FakeProcessStarts.alwaysRunning`.
let start = FakeProcessStarts.defaultStart

/// `entry` as the ledger holds it: with the process start it was recorded under.
func stamped(_ entry: HeldEntry, _ ms: Int64 = start) -> HeldEntry {
    var copy = entry
    copy.startMs = ms
    return copy
}

/// A ledger over a fake sink and a manual clock.
struct LedgerRig {
    let clock = ManualInputClock()
    let starts: FakeProcessStarts
    let sink: FakeEventSink
    let ledger: HeldLedger

    init(
        step: TimeInterval = 0, isStopped: @escaping @Sendable () -> Bool = { false },
        onPost: (@Sendable (InputEvent) -> Void)? = nil
    ) {
        sink = FakeEventSink(clock: clock, step: step, onPost: onPost)
        let starts = FakeProcessStarts()
        self.starts = starts
        ledger = HeldLedger(
            sink: sink, processStart: starts.source, clock: clock.source, isStopped: isStopped)
    }
}

/// Short event spellings for order assertions: "cmd↓{cmd}@4242".
func spell(_ event: InputEvent) -> String {
    let flags = Modifier.allCases.filter(event.flags.contains).map(name).joined(separator: ",")
    let arrow = event.down ? "↓" : "↑"
    let at = event.location.map { " at \(Int($0.x)),\(Int($0.y))" } ?? ""
    return "\(name(event.input))\(arrow){\(flags)}@\(event.pid)\(at)"
}

func name(_ modifier: Modifier) -> String {
    switch modifier {
    case .command: "cmd"
    case .shift: "shift"
    case .option: "opt"
    case .control: "ctrl"
    case .function: "fn"
    }
}

func name(_ input: HeldInput) -> String {
    switch input {
    case .key(let code): "k\(code)"
    case .modifier(let modifier): name(modifier)
    case .button(.left): "left"
    case .button(.right): "right"
    case .button(.other(let number)): "b\(number)"
    }
}

/// A thread-safe flag / counter / list for values seen inside callbacks.
final class Box<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var value: T

    init(_ value: T) {
        self.value = value
    }

    var get: T { lock.withLock { value } }

    func update(_ change: (inout T) -> Void) { lock.withLock { change(&value) } }
}
