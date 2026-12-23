import Foundation
import HCProtocol
import Synchronization

/// What every stop path calls: hide all cursors now and show none again (F069 I-4). Never blocks.
public protocol OverlayHiding: AnyObject, Sendable {
    func hideAll()
}

/// F069 (docs/sprints/F069.md § 2.4, Rev 2 R2.4/R2.5/R2.18; ADR 0049): the client's one owner of the character
/// cursor and of the main thread.
/// - `prepare` runs on main, in the handlers factory, before the bridge task exists: the hello's capabilities
///   then read a settled `started`. It makes the process an accessory app (never `.regular`, never activated),
///   installs the quit delegate and holds an App Nap activity that still allows idle system sleep.
/// - `park` only runs: the AppKit loop when started, else `dispatchMain()` exactly as before F069.
/// - `handle` and `hideAll` never block their caller: a lock, then one `schedule` (main.async) per burst; the
///   renderer draws only the newest state per agent.
public final class OverlayHost: OverlayHiding, @unchecked Sendable {
    public static let offVariable = "HC_OVERLAY"
    public static let activityOptions: ProcessInfo.ActivityOptions = [
        .userInitiatedAllowingIdleSystemSleep, .latencyCritical,
    ]
    public static let activityReason = "handcuffs client session"
    public static let overflowLine = "handcuffs client: overlay: too many agents; extra cursors are not shown"

    private let shell: any AppShell
    private let makeRenderer: @Sendable () -> any OverlayRenderer
    private let schedule: @Sendable (@escaping @Sendable () -> Void) -> Void
    private let log: @Sendable (String) -> Void
    private let startedFlag = Atomic<Bool>(false)
    private let lock = NSLock()
    private var model = OverlayModel()
    private var pending: [OverlayCommand] = []
    private var flushScheduled = false
    private var overflowLogged = false
    private var renderer: (any OverlayRenderer)?
    /// Held for the life of the process (never ended): App Nap would slow the act path and the heartbeat.
    private var activity: (any NSObjectProtocol)?

    public init(
        shell: any AppShell, makeRenderer: @escaping @Sendable () -> any OverlayRenderer,
        schedule: @escaping @Sendable (@escaping @Sendable () -> Void) -> Void = {
            DispatchQueue.main.async(execute: $0)
        },
        log: @escaping @Sendable (String) -> Void = { fputs($0 + "\n", stderr) }
    ) {
        self.shell = shell
        self.makeRenderer = makeRenderer
        self.schedule = schedule
        self.log = log
    }

    /// The production host: the real shell and panels.
    public static func live() -> OverlayHost {
        OverlayHost(shell: RealAppShell(), makeRenderer: { PanelRenderer() })
    }

    /// Only the exact value `off` turns the overlay off (as `HC_STOP_TAP`): it is the disclosure side, so a
    /// near-miss keeps it on. No window-server session: always off.
    public static func enabled(environment: [String: String], session: Bool) -> Bool {
        session && environment[offVariable] != "off"
    }

    public var started: Bool { startedFlag.load(ordering: .acquiring) }

    /// On the main thread, before the bridge task is created. True iff the overlay will draw.
    @discardableResult
    public func prepare(environment: [String: String], onQuit: @escaping @Sendable () -> Void) -> Bool {
        guard Self.enabled(environment: environment, session: shell.hasWindowServerSession()) else {
            return false
        }
        guard shell.becomeAccessory(onQuit: onQuit) else { return false }
        let token = shell.beginActivity(options: Self.activityOptions, reason: Self.activityReason)
        let made = makeRenderer()
        lock.withLock {
            activity = token
            renderer = made
        }
        startedFlag.store(true, ordering: .releasing)
        return true
    }

    /// Where the main thread goes: the AppKit loop exactly when the overlay started (and so was announced).
    public enum ParkChoice: Equatable, Sendable { case appKit, mainQueue }

    public static func parkChoice(started: Bool) -> ParkChoice { started ? .appKit : .mainQueue }

    public var parkChoice: ParkChoice { Self.parkChoice(started: started) }

    public func park() -> Never {
        switch parkChoice {
        case .appKit: shell.run()
        case .mainQueue: shell.parkWithoutAppKit()
        }
    }

    /// The bridge's `onMessage`: only `overlay` matters, and only once started.
    public func handle(_ message: HCMessage) {
        guard started, case .overlay(let body) = message.body else { return }
        let agent = message.agent
        enqueue { $0.apply(cursor: body.cursor, colour: body.colour, agent: agent, notice: body.notice) }
    }

    /// Every stop path (first hook, latch observer, after release, after disarm). Latches even when not
    /// started, so nothing shows later.
    public func hideAll() {
        enqueue { $0.stopAll() }
    }

    /// The commands waiting for main (tests: bounded however long main stalls).
    var pendingCount: Int { lock.withLock { pending.count } }

    /// Security review L1: `pending` is compacted on every enqueue (at most one create and one place/hide per
    /// agent, so bounded by `OverlayModel.maxPanels`), and a stop replaces it with a single `hideAll`.
    private func enqueue(_ change: (inout OverlayModel) -> [OverlayCommand]) {
        let (needsFlush, overflowNow) = lock.withLock { () -> (Bool, Bool) in
            let commands = change(&model)
            pending = commands.contains(.hideAll) ? [.hideAll] : OverlayCommand.compact(pending + commands)
            let overflowNow = model.overflowed && !overflowLogged
            if overflowNow { overflowLogged = true }
            guard renderer != nil, !flushScheduled, !pending.isEmpty else { return (false, overflowNow) }
            flushScheduled = true
            return (true, overflowNow)
        }
        if overflowNow { log(Self.overflowLine) }
        if needsFlush { schedule { self.flush() } }
    }

    /// On main: draw the newest state.
    func flush() {
        let (commands, target) = lock.withLock { () -> ([OverlayCommand], (any OverlayRenderer)?) in
            let commands = OverlayCommand.compact(pending)
            pending = []
            flushScheduled = false
            return (commands, renderer)
        }
        if !commands.isEmpty { target?.apply(commands) }
    }
}
