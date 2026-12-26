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
        /// F057 LOW-2: the walker's label (title > description > help), compared with the press's S0.
        public var label: String?
        /// Engine R3 item 4 (plan § 2): under an `AXWebArea`. A tap there takes the real pointer, never AXPress.
        public var inWeb: Bool

        public init(
            node: AXNode, fingerprint: String, role: String, secure: Bool, label: String? = nil,
            inWeb: Bool = false
        ) {
            self.label = label
            self.inWeb = inWeb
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

    public var nowNs: @Sendable () -> Int64
    public var verify: @Sendable (HCMessage) -> RefusalReason?
    public var bringForwardInProgress: @Sendable () -> Bool
    public var privacy: @Sendable () -> PrivateLatch.State
    public var isOwn: @Sendable (Int32?, String) -> Bool
    public var frontmostPID: @Sendable () -> Int32?
    /// F179's `PreActReach` for the act's app (fresh, on the act queue): the verified pid with the same
    /// launch date, and window-server stage evidence. The one stage rule; nothing else decides reach.
    public var preAct: @Sendable (AppTarget) -> Bool
    /// The pid's on-screen layer-0 window bounds (window server), for the settled read.
    public var bounds: @Sendable (Int32) -> [Rect]
    /// Blocks the act queue for that many ms (the settled read, the launch poll); tests advance a fake clock.
    public var sleepMs: @Sendable (Int) -> Void
    /// A fresh bounded walk of the app; nil when it failed or was cut by the stop latch.
    public var walk: @Sendable (Int32) -> [WalkedRow]?
    public var focus: @Sendable (Int32) -> Focus
    public var secureInputOn: @Sendable () -> Bool
    /// F120 (row 9b, spec S-7): a user key or mouse button is physically down (HCClient.UserInput.isDown).
    public var userInputDown: @Sendable () -> Bool
    public var layout: any KeyLayoutSource
    public var edit: ActEdit
    public var launcher: AppLauncher
    /// F057: the press and its read-back (`ActPress`); `.unavailable` answers `failed/unsupported`.
    public var press: ActPressIO
    /// pointer-click (ADR 0071): the real-pointer fallback's reads (`PointerClick`); `.unavailable` never clicks.
    public var pointer: ActPointerIO

    public init(
        nowNs: @escaping @Sendable () -> Int64, verify: @escaping @Sendable (HCMessage) -> RefusalReason?,
        bringForwardInProgress: @escaping @Sendable () -> Bool,
        privacy: @escaping @Sendable () -> PrivateLatch.State,
        isOwn: @escaping @Sendable (Int32?, String) -> Bool,
        frontmostPID: @escaping @Sendable () -> Int32?, preAct: @escaping @Sendable (AppTarget) -> Bool,
        bounds: @escaping @Sendable (Int32) -> [Rect],
        sleepMs: @escaping @Sendable (Int) -> Void, walk: @escaping @Sendable (Int32) -> [WalkedRow]?,
        focus: @escaping @Sendable (Int32) -> Focus, secureInputOn: @escaping @Sendable () -> Bool,
        userInputDown: @escaping @Sendable () -> Bool = { false },
        layout: any KeyLayoutSource, edit: ActEdit, launcher: AppLauncher, press: ActPressIO = .unavailable,
        pointer: ActPointerIO = .unavailable
    ) {
        self.pointer = pointer
        self.nowNs = nowNs
        self.verify = verify
        self.bringForwardInProgress = bringForwardInProgress
        self.privacy = privacy
        self.isOwn = isOwn
        self.frontmostPID = frontmostPID
        self.preAct = preAct
        self.bounds = bounds
        self.sleepMs = sleepMs
        self.walk = walk
        self.userInputDown = userInputDown
        self.focus = focus
        self.secureInputOn = secureInputOn
        self.layout = layout
        self.edit = edit
        self.launcher = launcher
        self.press = press
    }
}

/// F049: the AX edit calls the insert executor makes (closures over `AXEditBackend`).
public struct ActEdit: Sendable {
    public var selectedRange: @Sendable (AXNode) -> (location: Int, length: Int)?
    public var canSetSelectedText: @Sendable (AXNode) -> Bool
    /// What the write call reported (never "verified" on its own: the read-back decides).
    public enum Write: Sendable, Equatable {
        case written
        /// The call timed out or couldn't complete (kAXErrorCannotComplete): it may still have written.
        case timedOut
        case failed
    }

    public var setSelectedText: @Sendable (AXNode, String) -> Write
    /// The value as a string, nil when unreadable, timed out, not a string or over `ActExecutor.readBackMax`.
    public var value: @Sendable (AXNode) -> String?
    /// F058: `kAXSelectedTextRange` is settable on the element.
    public var canSetSelectedRange: @Sendable (AXNode) -> Bool
    /// F058: sets the selected range (location, length) in UTF-16 units.
    public var setSelectedRange: @Sendable (AXNode, Int, Int) -> Write
    /// F060 focus-first: sets `kAXFocused` to true on the element (a put's target that isn't focused yet).
    public var setFocused: @Sendable (AXNode) -> Write

    public init(
        selectedRange: @escaping @Sendable (AXNode) -> (location: Int, length: Int)?,
        canSetSelectedText: @escaping @Sendable (AXNode) -> Bool,
        setSelectedText: @escaping @Sendable (AXNode, String) -> Write,
        value: @escaping @Sendable (AXNode) -> String?,
        canSetSelectedRange: @escaping @Sendable (AXNode) -> Bool,
        setSelectedRange: @escaping @Sendable (AXNode, Int, Int) -> Write,
        setFocused: @escaping @Sendable (AXNode) -> Write = { _ in .failed }
    ) {
        self.setFocused = setFocused
        self.selectedRange = selectedRange
        self.canSetSelectedText = canSetSelectedText
        self.setSelectedText = setSelectedText
        self.value = value
        self.canSetSelectedRange = canSetSelectedRange
        self.setSelectedRange = setSelectedRange
    }
}

/// F049 (Rev 2 V8): launching an app (music-fixes: it comes to the front).
public struct AppLauncher: Sendable {
    /// The location and signature verdict for a bundle id (`LaunchTrust`, within `ActExecutor.trustBudgetMs`).
    public enum Trust: Sendable, Equatable {
        case trusted(URL)
        case untrusted
        /// The signature check ran past its budget (W2): nothing is opened.
        case timedOut
    }

    public var trusted: @Sendable (String) -> Trust
    /// (bundle URL, bundle id): the kernel sees the app running, inside the bundle or as a signed code-sign
    /// clone of it (`RunningCheck`; never NSWorkspace's cached list).
    public var isRunning: @Sendable (URL, String) -> Bool
    /// Opens the app and brings it to the front; true iff the open call was accepted.
    public var open: @Sendable (URL) -> Bool

    public init(
        trusted: @escaping @Sendable (String) -> Trust, isRunning: @escaping @Sendable (URL, String) -> Bool,
        open: @escaping @Sendable (URL) -> Bool
    ) {
        self.trusted = trusted
        self.isRunning = isRunning
        self.open = open
    }
}

/// F049: what the client saw at each pid's last `ok` observation (the step start): the frontmost pid then,
/// the window bounds, and the highest gen it issued. Written by `ObserveService`, read by the act ladder
/// (rows 11, 12, 13). Pid identity and launch date are F179's `VerifiedApp` (PreActReach). Thread-safe.
public final class StepRecords: Sendable {
    public struct Entry: Equatable, Sendable {
        public var frontmostPID: Int32?
        public var bounds: [Rect]

        public init(frontmostPID: Int32?, bounds: [Rect]) {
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
