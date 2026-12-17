@testable import HCAppCore

/// F180 test fakes: running apps, counting task ids (test-only; production ids are random), a recording hot key
/// registrar, a settings spy and a recording host.
final class FakeWorkspace: TaskWorkspace {
    var front: TaskApp?
    var apps: [TaskApp]
    var dead: Set<Int32> = []
    private(set) var frontmostCalls = 0
    var log: [String] = []

    init(front: TaskApp?, apps: [TaskApp]) {
        self.front = front
        self.apps = apps
    }

    func frontmost() -> TaskApp? {
        frontmostCalls += 1
        log.append("frontmost")
        return front
    }

    func running() -> [TaskApp] { apps }
    func isRunning(_ app: TaskApp) -> Bool { !dead.contains(app.pid) }
}

final class CountingIDs: TaskIDSource {
    private var n = 0
    func next() -> String {
        n += 1
        let digits = String(n)
        return "tsk_" + String(repeating: "0", count: 16 - digits.count) + digits
    }
}

final class FakeRegistrar: HotkeyRegistrar {
    let api = HotkeyAPI.carbonRegisterEventHotKey
    var accept = true
    private(set) var log: [String] = []
    private(set) var registered: [HotkeySpec] = []
    var onPress: (() -> Void)?

    func register(_ spec: HotkeySpec, onPress: @escaping () -> Void) -> Bool {
        log.append("register \(Hotkey.encode(spec))")
        guard accept else { return false }
        registered.append(spec)
        self.onPress = onPress
        return true
    }

    func unregister() { log.append("unregister") }
}

final class FakeSettings: SettingsStore {
    var values: [String: String] = [:]
    private(set) var writes: [String] = []

    func string(forKey key: String) -> String? { values[key] }

    func set(_ value: String, forKey key: String) {
        writes.append(key)
        values[key] = value
    }
}

final class FakeSubmitter: TaskSubmitting {
    var accept = true
    private(set) var sent: [AppChannelCodec.AppMessage] = []

    func submit(_ message: AppChannelCodec.AppMessage) -> Bool {
        guard accept else { return false }
        sent.append(message)
        return true
    }
}

enum Apps {
    static let notes = TaskApp(pid: 101, bundleID: "com.apple.Notes", name: "Notes", isRegular: true)
    static let fixture = TaskApp(
        pid: 102, bundleID: "dev.handcuffs.FixtureApp", name: "FixtureApp", isRegular: true)
    static let safari = TaskApp(pid: 103, bundleID: "com.apple.Safari", name: "Safari", isRegular: true)
    static let us = TaskApp(pid: 104, bundleID: "dev.handcuffs.app", name: "handcuffs", isRegular: true)
    static let usReal = TaskApp(
        pid: 105, bundleID: "com.example.handcuffs", name: "handcuffs", isRegular: true)
    static let agent = TaskApp(pid: 106, bundleID: "com.example.Helper", name: "Helper", isRegular: false)
    static let badID = TaskApp(pid: 107, bundleID: "bad id\n", name: "Bad", isRegular: true)
}

/// A bar on fakes, wired like the app: one stop route (counted), a recording host, recorded presentation.
final class BarRig {
    let workspace: FakeWorkspace
    let model: TaskBarModel
    let host = FakeSubmitter()
    var stops = 0
    var presented: [TaskBarModel.Effect] = []
    private(set) var driver: TaskBarDriver!

    init(front: TaskApp? = Apps.notes, apps: [TaskApp] = [Apps.notes, Apps.fixture, Apps.us, Apps.agent]) {
        workspace = FakeWorkspace(front: front, apps: apps)
        model = TaskBarModel(workspace: workspace, ids: CountingIDs(), selfIDs: ["com.example.handcuffs"])
        driver = TaskBarDriver(
            model: model, stop: { [unowned self] in stops += 1 }, host: host,
            present: { [unowned self] in presented.append($0) })
    }

    func ready() { model.snapshot(Self.snap(.ready)) }

    static func snap(_ phase: SessionHost.Phase, mode: Mode = .rehearsal) -> SessionHost.Snapshot {
        SessionHost.Snapshot(phase: phase, mode: mode, agentName: "cli", unexpectedLive: false)
    }

    /// Opens over the frontmost app, as the hotkey handler does (capture first).
    func open() {
        driver.perform(model.open(captured: workspace.frontmost()))
    }

    func type(_ text: String) {
        model.edit(text)
        driver.handle(.submit)
    }

    var view: TaskBarViewModel { TaskBarViewModel(model) }
}

func progress(_ task: String, step: Int, kind: AppChannelCodec.Kind = .wouldDo, label: String? = "Add")
    -> TaskEvent
{
    .brain(
        .progress(
            AppChannelCodec.Progress(
                task: task, agent: "agt_cli", app: "com.apple.Notes", step: step, verb: .tap, kind: kind,
                label: label)))
}

func result(
    _ task: String, _ outcome: AppChannelCodec.Outcome, _ reason: AppChannelCodec.Reason? = nil,
    planned: Int = 1,
    denied: Int = 0
) -> TaskEvent {
    .brain(
        .result(
            AppChannelCodec.TaskResult(
                task: task, agent: "agt_cli", outcome: outcome, reason: reason, planned: planned,
                denied: denied)))
}
