import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// Every F029 client test lives in this suite (extended across files), so `swift test --filter
/// HCClientTests` runs them all. Fakes only: no AX, no window server, no TCC, no socket.
@Suite struct HCClientTests {}

/// Paths found from this file, so tests need no bundle or working directory.
enum ClientPaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let app = tests.deletingLastPathComponent().deletingLastPathComponent()
    static let sources = app.appendingPathComponent("Sources/HCClient")

    static func read(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }
}

let appID = "com.example.Sample"
let appPID: Int32 = 4242

/// One ordered log shared by the workspace, the AX counter and the AX backend, plus the queue each
/// workspace call ran on.
final class CallLog: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String] = []
    private var labels: [String?] = []
    private var mains: [Bool] = []

    func add(_ entry: String) {
        let label = DispatchQueue.getSpecific(key: ObserveService.queueKey)
        lock.withLock {
            items.append(entry)
            labels.append(label)
            mains.append(Thread.isMainThread)
        }
    }

    var entries: [String] { lock.withLock { items } }
    var queueLabels: [String?] { lock.withLock { labels } }
    var onMainThread: [Bool] { lock.withLock { mains } }
}

struct LoggingWorkspace: WorkspaceBackend {
    let inner: FakeWorkspace
    let log: CallLog

    func runningApp(pid: Int32) -> RunningApp? {
        log.add("workspace")
        return inner.runningApp(pid: pid)
    }

    func runningApps(bundleID: String) -> [RunningApp] {
        log.add("workspace")
        return inner.runningApps(bundleID: bundleID)
    }

    func windows(pid: Int32) -> [WindowFacts]? {
        log.add("workspace")
        return inner.windows(pid: pid)
    }

    func stageManagerActive() -> Bool? {
        log.add("workspace")
        return inner.stageManagerActive()
    }

    func displays() -> [Rect]? {
        log.add("workspace")
        return inner.displays()
    }

    func windowStates(pid: Int32, timeout: Double, budget: Double) -> [AXWindowState] {
        log.add("workspace")
        return inner.windowStates(pid: pid, timeout: timeout, budget: budget)
    }
}

struct LoggingCounter: AXWindowCounter {
    let inner: FakeAXCounter
    let log: CallLog

    func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int {
        log.add("count")
        return try inner.axWindowCount(pid: pid, timeout: timeout)
    }
}

struct LoggingBackend: AXBackend {
    let inner: FakeAXBackend
    let log: CallLog

    func application(pid: pid_t) -> AXNode {
        inner.application(pid: pid)
    }

    func setTimeout(_ node: AXNode, seconds: Double) throws {
        log.add("ax")
        try inner.setTimeout(node, seconds: seconds)
    }

    func rootWindowCount(of app: AXNode) throws -> Int? {
        log.add("ax")
        return try inner.rootWindowCount(of: app)
    }

    func rootWindows(of app: AXNode, max: Int) throws -> [AXNode]? {
        log.add("ax")
        return try inner.rootWindows(of: app, max: max)
    }

    func focusedElement(of app: AXNode) throws -> AXNode? {
        log.add("ax")
        return try inner.focusedElement(of: app)
    }

    func attributeCount(_ node: AXNode, _ name: AXAttr) throws -> Int? {
        log.add("ax")
        return try inner.attributeCount(node, name)
    }

    func attribute(_ node: AXNode, _ name: AXAttr, maxScalars: Int) throws -> AXAttrValue {
        log.add("ax")
        return try inner.attribute(node, name, maxScalars: maxScalars)
    }

    func attributeValues(_ node: AXNode, _ name: AXAttr, max: Int) throws -> [AXNode]? {
        log.add("ax")
        return try inner.attributeValues(node, name, max: max)
    }

    func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool {
        log.add("ax")
        return try inner.isSettable(node, name)
    }
}

/// What the service sent and whether it asked to exit.
final class Outbox: @unchecked Sendable {
    private let lock = NSLock()
    private var sent: [HCMessage] = []
    private var codes: [Int32] = []
    let done = DispatchSemaphore(value: 0)

    func send(_ message: HCMessage) {
        lock.withLock { sent.append(message) }
        done.signal()
    }

    func terminate(_ code: Int32) {
        lock.withLock { codes.append(code) }
        done.signal()
    }

    var messages: [HCMessage] { lock.withLock { sent } }
    var exits: [Int32] { lock.withLock { codes } }
}

/// A manual `Clock`: time moves only when a test advances it (here: on every backend call).
final class StepClock: Clock, @unchecked Sendable {
    struct Instant: InstantProtocol {
        let offset: Duration
        func advanced(by duration: Duration) -> Instant { Instant(offset: offset + duration) }
        func duration(to other: Instant) -> Duration { other.offset - offset }
        static func < (lhs: Instant, rhs: Instant) -> Bool { lhs.offset < rhs.offset }
    }

    private let lock = NSLock()
    private var current = Instant(offset: .zero)
    var now: Instant { lock.withLock { current } }
    var minimumResolution: Duration { .nanoseconds(1) }

    func advance(by duration: Duration) {
        lock.withLock { current = current.advanced(by: duration) }
    }

    func sleep(until deadline: Instant, tolerance: Duration?) async throws {
        lock.withLock { if current < deadline { current = deadline } }
    }
}

/// A reachable app with one on-screen window and a small form: window > group > [Save, Name, Password].
struct Scene {
    let log = CallLog()
    let workspace: FakeWorkspace
    let counter: FakeAXCounter
    let backend: FakeAXBackend

    init(
        apps: [RunningApp] = [RunningApp(pid: appPID, bundleID: appID, name: "Sample")],
        onScreen: Bool = true, counter: FakeAXCounter = FakeAXCounter(count: 1),
        windowTitle: String = "Sign up", tree: Bool = true
    ) {
        let bounds = Rect(x: 100, y: 100, w: 800, h: 600)
        workspace = FakeWorkspace(
            apps: apps,
            windows: [
                FakeWindow(
                    facts: WindowFacts(
                        ownerPID: appPID, onScreen: onScreen, layer: 0, bounds: bounds, alpha: 1.0))
            ]
        )
        self.counter = counter
        backend = Scene.form(title: windowTitle, tree: tree)
    }

    static func form(title: String, tree: Bool) -> FakeAXBackend {
        let fake = FakeAXBackend()
        guard tree else { return fake }
        let rect = { (x: Double, y: Double, w: Double, h: Double) in AXRect(x: x, y: y, width: w, height: h) }
        let window = fake.add(.init(role: "AXWindow", title: title, frame: rect(100, 100, 800, 600)))
        let group = fake.add(.init(role: "AXGroup", frame: rect(100, 100, 800, 600)), under: window)
        fake.add(.init(role: "AXButton", title: "Save", frame: rect(200, 140, 80, 24)), under: group)
        let name = fake.add(
            .init(role: "AXTextField", title: "Name", value: .string("Ada"), frame: rect(110, 200, 200, 24)),
            under: group)
        fake.update(name) { $0.valueSettable = true }
        fake.add(
            .init(
                role: "AXSecureTextField", title: "Password", value: .string("SENTINEL"),
                frame: rect(110, 240, 200, 24)),
            under: group)
        return fake
    }

    func service(_ outbox: Outbox, clock: some Clock<Duration> = ContinuousClock()) -> ObserveService {
        ObserveService(
            workspace: LoggingWorkspace(inner: workspace, log: log),
            counter: LoggingCounter(inner: counter, log: log),
            backend: LoggingBackend(inner: backend, log: log), clock: clock,
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) })
    }
}

/// An `observe` request as the brain sends it (decoded from wire JSON, so it went through the schema).
func observeMessage(
    bundle: String = appID, pid: Int? = nil, budget: Int = 250, agent: String = "agt_cli", step: Bool = false
) throws -> HCMessage {
    let pidText = pid.map(String.init) ?? "null"
    let json =
        "{\"agent\":\"\(agent)\",\"body\":{\"app\":{\"bundle_id\":\"\(bundle)\",\"pid\":\(pidText)},"
        + "\"budget_ms\":\(budget),\"find\":null,\"private_app\":null,\"step\":\(step)},\"id\":\"msg_0001observe\","
        + "\"ts_ns\":1,\"type\":\"observe\",\"v\":1}"
    return try HCMessage.decode(line: Data(json.utf8))
}

func observeBody(bundle: String = appID, pid: Int? = nil, budget: Int = 250, step: Bool = false) throws
    -> ObserveBody
{
    guard
        case .observe(let body) = try observeMessage(bundle: bundle, pid: pid, budget: budget, step: step)
            .body
    else {
        throw ClientTestError.notObserve
    }
    return body
}

enum ClientTestError: Error {
    case notObserve
}

/// Runs one observe synchronously on the service's own queue, as `handle` would; nil unless observed.
func observeNow(_ service: ObserveService, _ body: ObserveBody) -> ObservationBody? {
    guard case .observed(let observed) = observeResult(service, body) else { return nil }
    return observed
}

/// The whole result of one observe, run on the service's queue (F042: `refused` and `notTrusted` too).
func observeResult(_ service: ObserveService, _ body: ObserveBody) -> ObserveResult {
    service.queue.sync { service.observe(body) }
}
