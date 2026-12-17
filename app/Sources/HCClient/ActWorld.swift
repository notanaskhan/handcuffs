import Foundation
import HCAccess
import HCInput
import HCProtocol
import HCReach
import Synchronization

/// F049: what the act path reads from the OS, as closures, so the check ladder (`ActChecks`) and the
/// executor (`ActExecutor`) run on fakes in tests and on the real backends in `ClientApp` only (G2).
/// Every read is fresh per act: nothing here caches.
public struct ActWorld: Sendable {
    /// One row of a fresh walk: the element behind it and what the ladder compares.
    public struct WalkedRow: Sendable {
        public var node: AXNode
        public var fingerprint: String
        public var role: String
        public var secure: Bool

        public init(node: AXNode, fingerprint: String, role: String, secure: Bool) {
            self.node = node
            self.fingerprint = fingerprint
            self.role = role
            self.secure = secure
        }
    }

    /// The app's focused element, as AX reports it right now.
    public enum Focus: Sendable {
        case none
        case element(AXNode, owner: Int32?)
        case unreadable
    }

    /// A fresh pre-act reach read: ok, and the target's on-screen window bounds (for the settled read).
    public struct ReachRead: Equatable, Sendable {
        public var ok: Bool
        public var bounds: [Rect]

        public init(ok: Bool, bounds: [Rect]) {
            self.ok = ok
            self.bounds = bounds
        }
    }

    public var nowNs: @Sendable () -> Int64
    public var verify: @Sendable (HCMessage) -> RefusalReason?
    public var bringForwardInProgress: @Sendable () -> Bool
    public var privacy: @Sendable () -> PrivateLatch.State
    public var isOwn: @Sendable (Int32?, String) -> Bool
    /// The running app for a pid: its bundle id and launch date.
    public var running: @Sendable (Int32) -> (bundleID: String?, launchDate: Date?)?
    public var frontmostPID: @Sendable () -> Int32?
    public var reach: @Sendable (Int32, String) -> ReachRead
    /// Blocks the act queue for that many ms (the settled read, the launch poll); tests advance a fake clock.
    public var sleepMs: @Sendable (Int) -> Void
    /// A fresh bounded walk of the app; nil when it failed or was cut by the stop latch.
    public var walk: @Sendable (Int32) -> [WalkedRow]?
    public var focus: @Sendable (Int32) -> Focus
    public var secureInputOn: @Sendable () -> Bool
    public var layout: any KeyLayoutSource
    public var edit: ActEdit
    public var launcher: AppLauncher

    public init(
        nowNs: @escaping @Sendable () -> Int64, verify: @escaping @Sendable (HCMessage) -> RefusalReason?,
        bringForwardInProgress: @escaping @Sendable () -> Bool,
        privacy: @escaping @Sendable () -> PrivateLatch.State,
        isOwn: @escaping @Sendable (Int32?, String) -> Bool,
        running: @escaping @Sendable (Int32) -> (bundleID: String?, launchDate: Date?)?,
        frontmostPID: @escaping @Sendable () -> Int32?,
        reach: @escaping @Sendable (Int32, String) -> ReachRead,
        sleepMs: @escaping @Sendable (Int) -> Void, walk: @escaping @Sendable (Int32) -> [WalkedRow]?,
        focus: @escaping @Sendable (Int32) -> Focus, secureInputOn: @escaping @Sendable () -> Bool,
        layout: any KeyLayoutSource, edit: ActEdit, launcher: AppLauncher
    ) {
        self.nowNs = nowNs
        self.verify = verify
        self.bringForwardInProgress = bringForwardInProgress
        self.privacy = privacy
        self.isOwn = isOwn
        self.running = running
        self.frontmostPID = frontmostPID
        self.reach = reach
        self.sleepMs = sleepMs
        self.walk = walk
        self.focus = focus
        self.secureInputOn = secureInputOn
        self.layout = layout
        self.edit = edit
        self.launcher = launcher
    }
}

/// F049: the AX edit calls the insert executor makes (closures over `AXEditBackend`).
public struct ActEdit: Sendable {
    public var selectedRange: @Sendable (AXNode) -> (location: Int, length: Int)?
    public var canSetSelectedText: @Sendable (AXNode) -> Bool
    /// True iff the write call reported success (never "verified" on its own: the read-back decides).
    public var setSelectedText: @Sendable (AXNode, String) -> Bool
    public var value: @Sendable (AXNode) -> String?

    public init(
        selectedRange: @escaping @Sendable (AXNode) -> (location: Int, length: Int)?,
        canSetSelectedText: @escaping @Sendable (AXNode) -> Bool,
        setSelectedText: @escaping @Sendable (AXNode, String) -> Bool,
        value: @escaping @Sendable (AXNode) -> String?
    ) {
        self.selectedRange = selectedRange
        self.canSetSelectedText = canSetSelectedText
        self.setSelectedText = setSelectedText
        self.value = value
    }
}

/// F049 (Rev 2 V8): launching an app in the background.
public struct AppLauncher: Sendable {
    /// The app's bundle URL if it passes the location and signature rules (`LaunchTrust`), else nil.
    public var trusted: @Sendable (String) -> URL?
    /// Some process's kernel executable path lies inside the bundle (never NSWorkspace's cached list).
    public var isRunning: @Sendable (URL) -> Bool
    /// Opens the app without activating it; true iff the open call was accepted.
    public var open: @Sendable (URL) -> Bool

    public init(
        trusted: @escaping @Sendable (String) -> URL?, isRunning: @escaping @Sendable (URL) -> Bool,
        open: @escaping @Sendable (URL) -> Bool
    ) {
        self.trusted = trusted
        self.isRunning = isRunning
        self.open = open
    }
}

/// F049: what the client saw at each pid's last `ok` observation (the step start): the app's launch date and
/// the frontmost pid then, the evidence bounds, and the highest gen it issued. Written by `ObserveService`,
/// read by the act ladder (rows 10, 11, 12, 13). Thread-safe.
public final class StepRecords: Sendable {
    public struct Entry: Equatable, Sendable {
        public var launchDate: Date?
        public var frontmostPID: Int32?
        public var bounds: [Rect]

        public init(launchDate: Date?, frontmostPID: Int32?, bounds: [Rect]) {
            self.launchDate = launchDate
            self.frontmostPID = frontmostPID
            self.bounds = bounds
        }
    }

    private let store = Mutex<(entries: [Int32: Entry], highestGen: Int64)>(([:], -1))

    public init() {}

    public func note(pid: Int32, _ entry: Entry, gen: Int64) {
        store.withLock { state in
            state.entries[pid] = entry
            state.highestGen = max(state.highestGen, gen)
        }
    }

    public func noteGen(_ gen: Int64) {
        store.withLock { $0.highestGen = max($0.highestGen, gen) }
    }

    public func entry(pid: Int32) -> Entry? { store.withLock { $0.entries[pid] } }

    public var highestGen: Int64 { store.withLock { $0.highestGen } }
}
