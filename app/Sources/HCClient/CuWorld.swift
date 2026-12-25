import CoreGraphics
import Foundation
import HCAccess
import HCCapture
import HCInput
import HCProtocol

/// vision-core (ADR 0073, docs/design/vision-first.md): the computer-use path's view of the OS, as closures so
/// tests run it on fakes. The real closures are built only in `CuWiring` (compiled, never run by tests).
public struct CuApp: Sendable, Equatable {
    public var pid: Int32
    public var bundleID: String?
    public var name: String?

    public init(pid: Int32, bundleID: String?, name: String?) {
        self.pid = pid
        self.bundleID = bundleID
        self.name = name
    }
}

/// What AX says about one element: facts only (no value is ever read), the frame for the fingerprint.
public struct CuElement: Sendable, Equatable {
    public var role: String?
    public var subrole: String?
    public var label: String?
    public var near: String?
    public var value: String?
    public var inWeb: Bool?
    public var frame: AXRect?
    /// vision-p2 (protocol v1.16): the Return structure facts (`HitAncestry`); nil is unknown.
    public var ancestry: HitAncestryFacts?
    /// v0.2 (protocol v1.19): the host of the web page that holds the element (its AXWebArea's AXURL); nil
    /// outside web content or when unread.
    public var site: String?
    /// click-identity (ADR 0082): the AX element itself (equality is `CFEqual`) and its `AXWindow`; nil when
    /// unread. Never sent anywhere: the pre-post check finds the judged element again with them.
    public var node: AXNode?
    public var window: AXNode?
    /// Security pass HIGH 2/3: the element's `AXParent` (its row, its pane): a twin must share it.
    public var parent: AXNode?
    /// 2026-12-25 (live: icon children of buttons were judged, unnamed and hover-swapped): the elements between
    /// the deepest one at the point and this judged control, read at judge time (they are part of it).
    public var inside: [AXNode] = []

    public init(
        role: String?, subrole: String?, label: String?, near: String? = nil, value: String? = nil,
        inWeb: Bool?,
        frame: AXRect?, ancestry: HitAncestryFacts? = nil, site: String? = nil, node: AXNode? = nil,
        window: AXNode? = nil, parent: AXNode? = nil
    ) {
        self.parent = parent
        self.site = site
        self.node = node
        self.window = window
        self.role = role
        self.subrole = subrole
        self.label = label
        self.near = near
        self.value = value
        self.inWeb = inWeb
        self.frame = frame
        self.ancestry = ancestry
    }

    public var secure: Bool { role == "AXSecureTextField" || subrole == "AXSecureTextField" }

    /// The fingerprint the stale-click guard compares: owner, role, subrole, label and the frame bucket.
    public func fingerprint(owner: String?) -> String {
        let frame = self.frame.flatMap { f -> WalkFrame? in
            guard f.x.isFinite, f.y.isFinite, f.width.isFinite, f.height.isFinite,
                abs(f.x) < 1e6, abs(f.y) < 1e6, abs(f.width) < 1e6, abs(f.height) < 1e6
            else { return nil }
            return WalkFrame(x: Int(f.x), y: Int(f.y), w: max(0, Int(f.width)), h: max(0, Int(f.height)))
        }
        return Fingerprint.make(
            FingerprintInput(
                role: role ?? "?", label: label, frame: frame, content: subrole, path: [],
                // security pass MEDIUM (v1.19): the page's host is part of the identity, so a tab switch to
                // another site between the gate and the post is stale (nil outside web content: unchanged)
                window: site.map { "\(owner ?? "")@\($0)" } ?? owner))
    }
}

public struct CuWorld: Sendable {
    public var nowNs: @Sendable () -> Int64
    public var verify: @Sendable (HCMessage) -> RefusalReason?
    public var privateMode: @Sendable () -> Bool
    public var frontApp: @Sendable () -> CuApp?
    /// The owner of the topmost normal window under a global point (never our own windows), or nil.
    public var appAt: @Sendable (InputPoint) -> CuApp?
    public var element: @Sendable (Int32, InputPoint) -> CuElement?
    public var focused: @Sendable (Int32) -> CuElement?
    public var isOwn: @Sendable (Int32, String?) -> Bool
    public var userInputDown: @Sendable () -> Bool
    public var secureInputOn: @Sendable () -> Bool
    public var sleepMs: @Sendable (Int) -> Void
    public var pointer: @Sendable () -> InputPoint?
    public var warp: @Sendable (InputPoint) -> Bool
    public var layout: any KeyLayoutSource
    public var launcher: AppLauncher
    public var paste: @Sendable (String, () -> Bool) -> Bool
    // vision-p2 (ADR 0076)
    /// Phase A: one of handcuffs' own windows over the point, and whether it lets a click through (OwnWindows).
    public var ownCover: @Sendable (InputPoint) -> OwnWindows.Cover = { _ in .none }
    /// click-identity (ADR 0082): the element of the pid at the point and its ancestors (nearest first).
    public var chain: @Sendable (Int32, InputPoint) -> [CuLink] = { _, _ in [] }
    /// click-identity: the judged element re-read (if it still exists) and the elements of its window with its
    /// role and label near its frame, each with fresh facts (bounded walk). Filtered again by `CuIdentity`.
    public var candidates: @Sendable (Int32, CuElement) -> [CuElement] = { _, _ in [] }
    /// ADR 0082: the front window's change snapshot (`CuSnapshot`) for the step's pid; nil when unreadable.
    public var snapshot: @Sendable (Int32) -> CuSnapshot? = { _ in nil }
    /// The user moved, clicked or typed in the last 250 ms (`ScreenOwner.userActive`).
    public var userActive: @Sendable () -> Bool
    /// No user key down for 500 ms (`ScreenOwner.typingPaused`).
    public var typingPaused: @Sendable () -> Bool
    /// The app's front window is a private browsing window (`PrivateWindow`; browsers only).
    public var privateWindow: @Sendable (Int32) -> Bool
    /// Whether the app at the URL is one of the handlers for the web URL.
    public var opensURL: @Sendable (URL, URL) -> Bool
    /// Opens the web URL with exactly that app.
    public var openURL: @Sendable (URL, URL) -> Bool
    /// Spotlight's pid while its search window is up and frontmost, else nil.
    public var spotlight: @Sendable () -> Int32?
    /// The front window's title, URL summary and labelled controls (global points) for the screen context.
    public var windowContext: @Sendable (CuApp) -> CuWindowContext?
    /// sys-controls (ADR 0078): the `window` tool's apps, windows and displays.
    public var windows: CuWindows
    /// file-tools (ADR 0079): the app's front normal window, global points (a `screenshot` of the front window).
    public var frontWindowFrame: @Sendable (Int32) -> CaptureRect?
    /// file-tools security pass M5: the owners of every on-screen normal window.
    public var visibleApps: @Sendable () -> [Int32]

    public init(
        nowNs: @escaping @Sendable () -> Int64, verify: @escaping @Sendable (HCMessage) -> RefusalReason?,
        privateMode: @escaping @Sendable () -> Bool, frontApp: @escaping @Sendable () -> CuApp?,
        appAt: @escaping @Sendable (InputPoint) -> CuApp?,
        element: @escaping @Sendable (Int32, InputPoint) -> CuElement?,
        focused: @escaping @Sendable (Int32) -> CuElement?,
        isOwn: @escaping @Sendable (Int32, String?) -> Bool,
        userInputDown: @escaping @Sendable () -> Bool, secureInputOn: @escaping @Sendable () -> Bool,
        sleepMs: @escaping @Sendable (Int) -> Void, pointer: @escaping @Sendable () -> InputPoint?,
        warp: @escaping @Sendable (InputPoint) -> Bool, layout: any KeyLayoutSource, launcher: AppLauncher,
        paste: @escaping @Sendable (String, () -> Bool) -> Bool,
        userActive: @escaping @Sendable () -> Bool = { false },
        typingPaused: @escaping @Sendable () -> Bool = { true },
        privateWindow: @escaping @Sendable (Int32) -> Bool = { _ in false },
        opensURL: @escaping @Sendable (URL, URL) -> Bool = { _, _ in false },
        openURL: @escaping @Sendable (URL, URL) -> Bool = { _, _ in false },
        spotlight: @escaping @Sendable () -> Int32? = { nil },
        windowContext: @escaping @Sendable (CuApp) -> CuWindowContext? = { _ in nil },
        windows: CuWindows = .none,
        frontWindowFrame: @escaping @Sendable (Int32) -> CaptureRect? = { _ in nil },
        visibleApps: @escaping @Sendable () -> [Int32] = { [] }
    ) {
        self.nowNs = nowNs
        self.verify = verify
        self.privateMode = privateMode
        self.frontApp = frontApp
        self.appAt = appAt
        self.element = element
        self.focused = focused
        self.isOwn = isOwn
        self.userInputDown = userInputDown
        self.secureInputOn = secureInputOn
        self.sleepMs = sleepMs
        self.pointer = pointer
        self.warp = warp
        self.layout = layout
        self.launcher = launcher
        self.paste = paste
        self.userActive = userActive
        self.typingPaused = typingPaused
        self.privateWindow = privateWindow
        self.opensURL = opensURL
        self.openURL = openURL
        self.spotlight = spotlight
        self.windowContext = windowContext
        self.windows = windows
        self.frontWindowFrame = frontWindowFrame
        self.visibleApps = visibleApps
    }
}

/// The shots this task's screens produced (the mapping each `hit_test` and `input` names), newest last.
public final class CuShots: @unchecked Sendable {
    public static let capacity = 16
    private let lock = NSLock()
    private var shots: [(String, ShotFrame)] = []
    /// click-identity (ADR 0082): what this task's hit-tests judged, by fingerprint.
    public let judged = CuJudged()

    public init() {}

    public func add(_ id: String, _ shot: ShotFrame) {
        lock.withLock {
            shots.append((id, shot))
            if shots.count > Self.capacity { shots.removeFirst(shots.count - Self.capacity) }
        }
    }

    public func get(_ id: String) -> ShotFrame? { lock.withLock { shots.last { $0.0 == id }?.1 } }

    public var latest: (String, ShotFrame)? { lock.withLock { shots.last } }

    public static func newID() -> String {
        var bytes = [UInt8](repeating: 0, count: 8)
        for i in bytes.indices { bytes[i] = UInt8.random(in: 0...255) }
        return "shot_" + bytes.map { String(format: "%02x", $0) }.joined()
    }
}
