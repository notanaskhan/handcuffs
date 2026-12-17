import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import HCReach
import HCReachTestSupport
import HCStop
import Testing

@testable import HCClient

/// F065 test support: a fake bundle filesystem, a manual monotonic clock, synthetic Electron-shaped trees
/// and a rig that runs `ObserveService` with the probe over fakes only (no AX, no TCC, no real app).

let editorID = "com.example.Editor"
let editorPID: Int32 = 5151
let editorPath = "/Applications/Editor.app"
let editorLaunch = Date(timeIntervalSince1970: 1_700_000_000)
let editorLaunchMs = ProcessFacts.millis(editorLaunch)
let editorKey = LaunchKey(pid: editorPID, bundleID: editorID, launchMs: editorLaunchMs)

/// Lets a test hand a non-Sendable fake to a `@Sendable` closure. Tests drive it from one queue at a time.
struct Unchecked<Value>: @unchecked Sendable {
    let value: Value
}

/// Reports `isDirectory` true only for `<electron path> + marker`; logs every call.
final class FakeBundleFS: BundleFS, @unchecked Sendable {
    private let lock = NSLock()
    private var log: [String] = []
    let electron: Set<String>

    init(electron: Set<String> = [editorPath]) {
        self.electron = electron
    }

    func isDirectory(_ path: String) -> Bool {
        lock.withLock { log.append(path) }
        return electron.contains { $0 + ElectronDetect.marker == path }
    }

    var calls: [String] { lock.withLock { log } }
}

/// A monotonic `now` that moves only when a test sets it.
final class ManualNow: @unchecked Sendable {
    private let lock = NSLock()
    private var current: Duration = .zero

    func set(_ seconds: Double) {
        lock.withLock { current = .milliseconds(Int64((seconds * 1000).rounded())) }
    }
    func advance(_ seconds: Double) {
        lock.withLock { current += .milliseconds(Int64((seconds * 1000).rounded())) }
    }
    var now: @Sendable () -> Duration { { self.lock.withLock { self.current } } }
}

/// The shape of one synthetic window: window row + `buttons` (the first `named` titled) + unlabelled static
/// texts, and optionally one text area.
struct TreeSpec {
    var buttons: Int
    var named: Int
    var statics: Int
    var editor: (value: AXAttrValue, width: Double, height: Double, editable: Bool)?

    /// Cursor-like before the flag: 24 rows, 6 pressable, 4 named (window + 3 buttons).
    static let hidden = TreeSpec(buttons: 6, named: 3, statics: 17)
    /// Cursor-like after the flag: 500 elements under one group (the walk takes 200 children per node).
    static let grown = TreeSpec(buttons: 300, named: 200, statics: 199)
    /// Granola-like: 12 rows, then 13.
    static let granola = TreeSpec(buttons: 3, named: 1, statics: 8)
    static let granolaAfter = TreeSpec(buttons: 3, named: 1, statics: 9)
    /// Rich by every rule: 60 rows, 50 pressable, all named.
    static let rich = TreeSpec(buttons: 50, named: 50, statics: 9)
}

enum ProbeTrees {
    static let window = AXRect(x: 100, y: 100, width: 800, height: 600)

    /// Adds one window built from `spec` (not yet among the fake's root windows) and returns its index.
    @discardableResult
    static func add(_ spec: TreeSpec, to fake: FakeAXBackend) -> Int {
        let windowIndex = fake.add(.init(role: "AXWindow", title: "Main", frame: window))
        let group = fake.add(.init(role: "AXGroup", frame: window), under: windowIndex)
        var slot = 0
        func frame() -> AXRect {
            defer { slot += 1 }
            return AXRect(
                x: 110 + Double(slot % 20) * 39, y: 110 + Double(slot / 20) * 20, width: 30, height: 16)
        }
        for index in 0..<spec.buttons {
            fake.add(
                .init(role: "AXButton", title: index < spec.named ? "B\(index)" : nil, frame: frame()),
                under: group)
        }
        for _ in 0..<spec.statics {
            fake.add(.init(role: "AXStaticText", value: .string("s"), frame: frame()), under: group)
        }
        if let editor = spec.editor {
            let area = fake.add(
                .init(
                    role: "AXTextArea", title: "Editor", value: editor.value,
                    frame: AXRect(x: 110, y: 160, width: editor.width, height: editor.height)),
                under: windowIndex)
            fake.update(area) { $0.valueSettable = editor.editable }
        }
        return windowIndex
    }

    /// A fake whose root window is `before`; `show(after:)` swaps in the other one.
    static func backend(_ before: TreeSpec, after: TreeSpec? = nil) -> (
        FakeAXBackend, first: Int, second: Int?
    ) {
        let fake = FakeAXBackend()
        let first = add(before, to: fake)
        let second = after.map { add($0, to: fake) }
        fake.windows = [first]
        return (fake, first, second)
    }
}

/// `ObserveService` + probe + lease over fakes, with the crash record in a temp run dir.
final class ProbeRig: @unchecked Sendable {
    let flags: FakeAXFlagBackend
    let fs: FakeBundleFS
    let clock = ManualNow()
    let dir = TempDir()
    let fake: FakeAXBackend
    let workspace: FakeWorkspace
    let latch: StopLatch
    let lease: AXFlagLease
    let probe: ElectronProbe
    let service: ObserveService
    let journal: AXFlagJournal
    let first: Int
    let second: Int?

    init(
        _ before: TreeSpec, grows after: TreeSpec? = nil, apps: [RunningApp]? = nil,
        fs: FakeBundleFS = FakeBundleFS(),
        flags: FakeAXFlagBackend = FakeAXFlagBackend(), privateMode: PrivateLatch = PrivateLatch(),
        latch: StopLatch = StopLatch(), own: OwnApps = OwnApps(pids: [], bundleIDs: []),
        offSwitch: Bool = false,
        runDir: String? = nil
    ) {
        (fake, first, second) = ProbeTrees.backend(before, after: after)
        self.flags = flags
        self.fs = fs
        self.latch = latch
        let running =
            apps ?? [
                RunningApp(
                    pid: editorPID, bundleID: editorID, name: "Editor", launchDate: editorLaunch,
                    bundlePath: editorPath)
            ]
        let bounds = Rect(x: 100, y: 100, w: 800, h: 600)
        workspace = FakeWorkspace(
            apps: running,
            windows: running.map {
                FakeWindow(
                    facts: WindowFacts(ownerPID: $0.pid, onScreen: true, layer: 0, bounds: bounds, alpha: 1.0)
                )
            })
        let facts = Unchecked(value: workspace)
        let store = HeldInputStore(directory: runDir ?? dir.path)
        journal = AXFlagJournal(store: store, writer: HeldInputContents.Writer(pid: 777, startMs: 1_000))
        lease = AXFlagLease(
            backend: flags, records: journal,
            identity: { pid in
                facts.value.apps.first { $0.pid == pid }.map {
                    AppIdentity(bundle: $0.bundleID, launchMs: $0.launchDate.map(ProcessFacts.millis))
                }
            }, now: clock.now, isStopped: { latch.isStopped })
        probe = ElectronProbe(
            lease: lease, backend: flags, fs: fs,
            appFacts: { pid in facts.value.apps.first { $0.pid == pid } },
            own: own, now: clock.now, newSetsOff: offSwitch)
        if let second {
            let swap = Unchecked(value: fake)
            flags.onSet = { write in
                if write.on { swap.value.windows = [second] }
            }
        }
        service = ObserveService(
            workspace: workspace, counter: FakeAXCounter(count: 1), backend: fake, clock: StepClock(),
            send: { _ in }, terminate: { _ in }, privateMode: privateMode, isStopped: { latch.isStopped },
            probe: probe)
    }

    /// One observe at `seconds` on the manual clock; the whole result.
    func result(at seconds: Double, agent: String? = "agt_cli", bundle: String = editorID) throws
        -> ObserveResult
    {
        clock.set(seconds)
        let body = try observeBody(bundle: bundle)
        return service.queue.sync { service.observe(body, agent: agent) }
    }

    /// The capability one observe at `seconds` reported (nil when nothing was observed).
    func capability(at seconds: Double, agent: String? = "agt_cli", bundle: String = editorID) throws
        -> ObservationCapability?
    {
        guard case .observed(let body) = try result(at: seconds, agent: agent, bundle: bundle) else {
            return nil
        }
        return body.capability
    }

    var journalBytes: String? {
        guard
            case .data(let data) = journal.store.rawRead(
                journal.name, maxBytes: AXFlagJournal.maxBytes, isName: AXFlagJournal.isName)
        else { return nil }
        return String(decoding: data, as: UTF8.self)
    }
}
