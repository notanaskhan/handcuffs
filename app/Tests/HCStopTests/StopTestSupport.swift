import Foundation
import HCStop
import HCStopTestSupport
import Testing

/// Every F031 test lives in this suite (extended across files), so `swift test --filter HCStopTests`
/// runs them all. Fakes only: no event tap, no TCC, no posted input.
/// Serialized: the tests block on semaphores, and running them in parallel would tie up the shared
/// cooperative thread pool and starve other suites' async tests (seen as HCBridge timeouts).
@Suite(.serialized) struct HCStopTests {}

/// Paths found from this file, so tests need no bundle or working directory.
enum StopPaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let app = tests.deletingLastPathComponent().deletingLastPathComponent()
    static let allSources = app.appendingPathComponent("Sources")
    static let sources = allSources.appendingPathComponent("HCStop")
    static let support = allSources.appendingPathComponent("HCStopTestSupport")

    static func swiftFiles(in dir: URL) throws -> [URL] {
        try FileManager.default.contentsOfDirectory(atPath: dir.path)
            .filter { $0.hasSuffix(".swift") }.sorted().map { dir.appendingPathComponent($0) }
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

/// A thread-safe recorder for values seen inside callbacks.
final class Recorder<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [T] = []

    func append(_ item: T) { lock.withLock { items.append(item) } }

    var values: [T] { lock.withLock { items } }
}

/// A thread-safe flag.
final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false

    func set() { lock.withLock { value = true } }

    var isSet: Bool { lock.withLock { value } }
}

/// A controller over fakes, plus what its callbacks saw. `onStop`/`onTapLost` signal semaphores.
struct Rig {
    let tap = FakeTap()
    let clock = ManualClock()
    let timer = ManualTimer()
    let stops = Recorder<StopReason>()
    let losses = Recorder<Bool>()
    let stopSignal = DispatchSemaphore(value: 0)
    let lostSignal = DispatchSemaphore(value: 0)
    let controller: StopController

    init(
        onStop extra: @escaping @Sendable (StopLatch) -> Void = { _ in },
        onTapLost extraLost: @escaping @Sendable () -> Void = {}
    ) {
        let latch = StopLatch()
        let (stops, losses, stopSignal, lostSignal) = (stops, losses, stopSignal, lostSignal)
        controller = StopController(
            backend: tap, latch: latch, clock: clock.source, timer: timer,
            onStop: { reason in
                extra(latch)
                stops.append(reason)
                stopSignal.signal()
            },
            onTapLost: {
                extraLost()
                losses.append(latch.isStopped)
                lostSignal.signal()
            })
    }

    /// Esc key-downs at the given offsets (seconds) from the clock's current time.
    func escs(at offsets: [TimeInterval]) {
        let base = clock.now
        for offset in offsets {
            clock.set(base + offset)
            tap.key()
        }
    }

    /// Waits for `count` `onStop` calls, then gives a little time for any extra call to show up.
    func waitForStops(_ count: Int) -> Int {
        for _ in 0..<count where stopSignal.wait(timeout: .now() + 2) == .timedOut { break }
        _ = stopSignal.wait(timeout: .now() + 0.05)
        return stops.values.count
    }

    /// Positive checks use the long default; checks that expect no loss pass a short `within`.
    func waitForLoss(within seconds: Double = 2) -> Bool {
        let got = lostSignal.wait(timeout: .now() + seconds) == .success
        _ = lostSignal.wait(timeout: .now() + 0.05)
        return got
    }
}
