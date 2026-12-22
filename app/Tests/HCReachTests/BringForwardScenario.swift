import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport

/// The common F052 engine scenario (contract "Tests"): home = Terminal (pid 100), target = Notes (pid 501),
/// Stage Manager on, Notes' one window not on screen and no AX windows, so Reach says `off_stage`.
/// Activating Notes makes it frontmost after 20 ms; activating home brings it back after 65 ms.
final class BringForwardScenario {
    static let home: Int32 = 100
    static let target: Int32 = notesPID
    static let safari: Int32 = 300
    static let accessory: Int32 = 400

    let clock = ManualReachClock()
    let timeline: ReachTimeline
    let workspace: FakeWorkspace
    let ax = FakeAXCounter(count: 0)
    let activator: FakeActivator
    var stopped = false
    /// F053: Secure Event Input as the restore step reads it.
    var secureInput = false
    var ownPIDs: Set<Int32> = [999]
    var limits = BringForwardLimits()
    /// reach-any: the window steps' fake (nil: the F052/F053 engine, no window steps).
    var windows: FakeWindowRepair?
    private var built: BringForward<FakeWorkspace, FakeAXCounter, FakeActivator, ManualReachClock>?

    init() {
        timeline = ReachTimeline(clock: clock)
        workspace = FakeWorkspace(apps: [notesApp()], windows: [window(onScreen: false)], stageManager: true)
        activator = FakeActivator(
            clock: clock, front: Self.home,
            apps: [
                Self.facts(Self.home, "com.apple.Terminal"),
                ActivationFacts(
                    pid: Self.target, bundleID: notesID, launchDate: notesLaunch, terminated: false,
                    hidden: false,
                    regular: true),
                Self.facts(Self.safari, "com.apple.Safari"),
                Self.facts(Self.accessory, "com.example.MenuExtra", regular: false),
            ])
        activator.landing = [Self.target: .milliseconds(20), Self.home: .milliseconds(65)]
    }

    static func facts(_ pid: Int32, _ bundleID: String, regular: Bool = true) -> ActivationFacts {
        ActivationFacts(
            pid: pid, bundleID: bundleID,
            launchDate: Date(timeIntervalSince1970: 1_700_000_000 + Double(pid)),
            terminated: false, hidden: false, regular: regular)
    }

    /// Notes' window comes on screen with one AX window at `time`.
    func reachable(at time: Duration) {
        timeline.at(time) { [workspace, ax] in
            workspace.windowsByPID[notesPID] = [window(onScreen: true)]
            ax.result = .success(1)
        }
    }

    var engine: BringForward<FakeWorkspace, FakeAXCounter, FakeActivator, ManualReachClock> {
        if let built { return built }
        let made = BringForward(
            workspace: workspace, ax: ax, activator: activator, clock: clock,
            pause: { [timeline] in timeline.pause($0) }, isStopped: { [unowned self] in self.stopped },
            isOwn: { [unowned self] pid, _ in self.ownPIDs.contains(pid) }, limits: limits,
            secureInput: { [unowned self] in self.secureInput }, windows: windows)
        built = made
        return made
    }

    func run(waitMs: Int = 300, pid: Int32? = notesPID, agent: String = "agt_main", hold: Bool = false)
        -> BringForwardReport
    {
        engine.run(
            BringForwardRequest(
                agent: agent, actionID: "act_1", bundleID: notesID, pid: pid, waitMs: waitMs, hold: hold))
    }

    /// The pid frontmost now (read without logging a call).
    var front: Int32? { activator.report().ax }

    func activations(of pid: Int32) -> Int {
        activator.activateCalls.filter {
            if case .activate(let p, _) = $0 { return p == pid }
            return false
        }.count
    }
}
