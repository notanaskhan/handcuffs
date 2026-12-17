import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// Every F022 test lives in this suite (extended across files), so `swift test --filter HCAccessWalkTests`
/// runs them all.
@Suite struct HCAccessWalkTests {}

/// Paths found from this file, so tests need no bundle or working directory.
enum AccessPaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let trees = tests.appendingPathComponent("Trees")
    static let app = tests.deletingLastPathComponent().deletingLastPathComponent()
    static let sources = app.appendingPathComponent("Sources/HCAccess")

    static func swiftFiles(in dir: URL) throws -> [URL] {
        try FileManager.default.contentsOfDirectory(atPath: dir.path)
            .filter { $0.hasSuffix(".swift") }.sorted().map { dir.appendingPathComponent($0) }
    }

    static func read(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }
}

func loadTree(_ name: String) throws -> FakeAXBackend {
    try FakeAXBackend(json: Data(contentsOf: AccessPaths.trees.appendingPathComponent("\(name).json")))
}

/// A walk on a frozen fake clock (F023): the budget never runs out and `walkMicros` is 0, so F022/F024
/// expectations (including whole-`WalkResult` equality) are unaffected by wall time.
func walk(_ backend: FakeAXBackend, limits: WalkLimits = WalkLimits()) -> WalkResult {
    Walker.walk(pid: 4242, backend: backend, limits: limits, clock: FakeClock())
}

/// A manual `Clock` for tests: time moves only when a test calls `advance`.
final class FakeClock: Clock, @unchecked Sendable {
    struct Instant: InstantProtocol {
        let offset: Duration

        func advanced(by duration: Duration) -> Instant { Instant(offset: offset + duration) }
        func duration(to other: Instant) -> Duration { other.offset - offset }
        static func < (lhs: Instant, rhs: Instant) -> Bool { lhs.offset < rhs.offset }
    }

    private(set) var now = Instant(offset: .zero)
    var minimumResolution: Duration { .nanoseconds(1) }
    var elapsed: Duration { now.offset }

    func advance(by duration: Duration) {
        now = now.advanced(by: duration)
    }

    func sleep(until deadline: Instant, tolerance: Duration?) async throws {
        if now < deadline { now = deadline }
    }
}

func ms(_ value: Int) -> Duration {
    .milliseconds(value)
}

func frame(_ x: Int, _ y: Int, _ w: Int, _ h: Int) -> WalkFrame {
    WalkFrame(x: x, y: y, w: w, h: h)
}

/// Element shorthand for hand-built trees.
func element(
    _ role: String?, title: String? = nil, description: String? = nil, help: String? = nil,
    subrole: String? = nil, value: AXAttrValue = .missing, frame: AXRect? = nil
) -> FakeAXBackend.Element {
    FakeAXBackend.Element(
        role: role, subrole: subrole, title: title, description: description, help: help, value: value,
        frame: frame)
}

/// A window holding one group whose children are `children`; returns the backend and child indices.
func groupOf(
    _ children: [FakeAXBackend.Element], groupLabel: String? = nil
) -> (FakeAXBackend, [Int]) {
    let fake = FakeAXBackend()
    let window = fake.add(element("AXWindow"))
    let group = fake.add(element("AXGroup", description: groupLabel), under: window)
    let indices = children.map { fake.add($0, under: group) }
    return (fake, indices)
}

/// A long string of non-BMP scalars (each emoji is one scalar, two UTF-16 units).
func emoji(_ count: Int) -> String {
    String(repeating: "\u{1F600}", count: count)
}
