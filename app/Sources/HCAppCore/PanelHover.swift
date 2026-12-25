import CoreGraphics

/// Phase A (general-agent.md § 7 last bullet; ADR 0068 amendment 2026-12-24): Housefly's step column never blocks a
/// click. Its window ignores the mouse except while the *user's* pointer rests on it (so its Stop, Undo and Try
/// again still work): the pointer is on the panel where the user's own last move left it (`Tracker`, by polling,
/// with no event monitor). A pointer the agent warped onto it (a warp posts no HID event) leaves the panel
/// click-through and hidden (`alpha` 0) for the click; it shows again once the pointer leaves. The client's
/// stale-click guard knows the column by its window `layer` (OwnWindows).
public enum PanelHover {
    /// The column's window level (`NSWindow.Level.floating` + 1), held equal to HCClient's
    /// `OwnWindows.passThroughLayer` by a client test.
    public static let layer = 4
    /// HCStop's `EventMarker.value` ("hccuffs1" in `eventSourceUserData`): every event the client posts carries it
    /// (held equal by a client test).
    public static let agentMarker: Int64 = 0x6863_6375_6666_7331

    /// Security pass HIGH 2, defence in depth: a mouse event on one of our panels that the agent posted (it
    /// carries the marker, or nothing can be read) is dropped, so the agent can never press our own buttons. The
    /// card and the Live switch already take only HID-made clicks (ConfirmOrigin, LiveClick).
    public static func dropsAgentClick(userData: Int64?) -> Bool {
        guard let userData else { return true }
        return userData == agentMarker
    }

    /// How often the panel re-checks the pointer while shown (a warp posts no event).
    public static let checkSeconds = 0.05
    /// How close the pointer must still be to where the user's last event left it (points).
    static let slack: CGFloat = 0.5

    public struct Look: Equatable, Sendable {
        public let takesClicks: Bool
        public let alpha: Double
    }

    /// All in one coordinate space (AppKit's, y up). `lastUser` nil: no user event seen yet.
    public static func look(pointer: CGPoint, panel: CGRect, lastUser: CGPoint?) -> Look {
        guard panel.contains(pointer) else { return Look(takesClicks: false, alpha: 1) }
        let users =
            lastUser.map { abs($0.x - pointer.x) <= slack && abs($0.y - pointer.y) <= slack } ?? false
        return users ? Look(takesClicks: true, alpha: 1) : Look(takesClicks: false, alpha: 0)
    }

    /// Who moved the pointer, without any event monitor (guardrail G-T4): polled every `checkSeconds`, a pointer
    /// that moved while the HID system saw a real mouse move within `userMoveSeconds` moved by the user; one that
    /// moved with no such move was warped (the agent: a warp posts no HID event).
    public struct Tracker: Equatable, Sendable {
        public private(set) var lastUser: CGPoint?
        private var previous: CGPoint?

        public init() {}

        /// One poll: the pointer now and the seconds since the last HID mouse move or drag.
        public mutating func tick(pointer: CGPoint, hidMoveAge: Double) {
            defer { previous = pointer }
            guard let previous else {
                if hidMoveAge < PanelHover.userMoveSeconds { lastUser = pointer }
                return
            }
            if previous != pointer && hidMoveAge < PanelHover.userMoveSeconds { lastUser = pointer }
        }
    }

    /// A real mouse move this recent belongs to the pointer change seen by this poll.
    public static let userMoveSeconds = 0.1
}
