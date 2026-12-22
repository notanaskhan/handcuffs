import Foundation

// F052 bring-forward (ADR 0024): the activation seam. Implementations report facts and make the one
// activation request they're asked for; the probe and the engine decide everything else.

/// Fresh facts about one process (`NSRunningApplication` in the real backend). No window titles.
public struct ActivationFacts: Sendable, Equatable {
    public var pid: Int32
    public var bundleID: String?
    public var launchDate: Date?
    public var terminated: Bool
    public var hidden: Bool
    /// Activation policy `.regular` (an ordinary app with a Dock icon and menu bar).
    public var regular: Bool

    public init(
        pid: Int32, bundleID: String?, launchDate: Date?, terminated: Bool, hidden: Bool, regular: Bool
    ) {
        self.pid = pid
        self.bundleID = bundleID
        self.launchDate = launchDate
        self.terminated = terminated
        self.hidden = hidden
        self.regular = regular
    }

    /// A live, `.regular` app: the only kind that counts as the user's own choice of app.
    public var isUserApp: Bool { !terminated && regular }
}

/// Which activation call the system accepted.
public enum ActivationRung: String, Sendable, Equatable, CaseIterable {
    /// Accessibility set the app's `AXFrontmost` (the first rung since the human's 2026-12-22 decision, ADR 0024).
    case axFrontmost = "ax_frontmost"
    /// `activate(from:options:)` returned true (the fallback).
    case fromSource = "from_source"
    /// `activate(options:)` returned true (the primary).
    case plain
    /// Neither returned true.
    case denied
}

/// The frontmost app as three sources see it (Rev 2 item 1): the AX focused app, `NSWorkspace`'s
/// `frontmostApplication`, and the owner of the frontmost layer-0 window. Pids only.
public struct FrontmostReport: Sendable, Equatable {
    public var ax: Int32?
    public var workspace: Int32?
    public var window: Int32?

    public init(ax: Int32?, workspace: Int32?, window: Int32?) {
        self.ax = ax
        self.workspace = workspace
        self.window = window
    }

    /// How many of the three sources equal the AX answer (0 when AX is unknown).
    public var agree: Int {
        guard let ax else { return 0 }
        return [ax, workspace, window].filter { $0 == ax }.count
    }

    /// `ax=H ws=T win=-`: H home, T target, O another pid, - unknown.
    public func describe(home: Int32, target: Int32) -> String {
        func label(_ pid: Int32?) -> String {
            guard let pid else { return "-" }
            return pid == home ? "H" : pid == target ? "T" : "O"
        }
        return "ax=\(label(ax)) ws=\(label(workspace)) win=\(label(window))"
    }
}

/// The activation seam (ADR 0024). Never launches, unhides, un-minimizes or moves anything.
public protocol ActivationBackend {
    /// The app that receives key events, read fresh (the real backend: the AX focused application, read
    /// off-thread with a 50 ms deadline). nil = unknown, which never counts as home or as the user's app.
    func frontmost() -> Int32?
    /// Fresh facts for one pid; nil when there's no such process.
    func facts(pid: Int32) -> ActivationFacts?
    /// Requests activation of `pid`: `activate(options: [])`, then `activate(from: source, options: [])` if that
    /// returned false (ADR 0024, batch A evidence).
    func activate(pid: Int32, from source: Int32) -> ActivationRung
    /// The batch A probe only: makes exactly one rung's request and returns what it returned. `.denied`
    /// makes no request and returns false.
    func probe(pid: Int32, from source: Int32, rung: ActivationRung) -> Bool
    /// The batch A probe only: all three frontmost sources.
    func report() -> FrontmostReport
    /// Whether this app says it is frontmost (AX `AXFrontmost` on its application element, read with that
    /// element's own short timeout). nil = unknown. Rev 7: the bring-forward's first source for home and
    /// target, because the system-wide focused-app read can hang during a Stage Manager transition.
    func isFrontmost(pid: Int32) -> Bool?
}

/// How a frontmost pid relates to a bring-forward (Rev 2 item 4).
public enum FrontKind: Sendable, Equatable {
    case home
    case target
    /// A live `.regular` app that is neither: the user moved on.
    case other(Int32)
    /// nil, terminated, not `.regular`, or no facts: keep watching.
    case unknown

    public static func classify(
        _ pid: Int32?, home: Int32, target: Int32, facts: (Int32) -> ActivationFacts?
    ) -> FrontKind {
        guard let pid else { return .unknown }
        if pid == home { return .home }
        if pid == target { return .target }
        guard let info = facts(pid), info.pid == pid, info.isUserApp else { return .unknown }
        return .other(pid)
    }
}
