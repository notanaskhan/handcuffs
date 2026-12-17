import Foundation

/// F057 (docs/sprints/F057.md § 2.4–2.5 and § 14, ADR 0040): a bounded snapshot of what a press can visibly
/// change, taken right before the press and again after it, and the comparison that decides `verified`.
///
/// One snapshot makes at most 48 IPC calls, each behind a check of the stop flag and a 100 ms budget; the first
/// timed-out call ends it (the rest stays `.unknown`). Read order: the target (role, subrole, enabled, action
/// names before the press only, title, description, value under `mayReadValue`, selected, expanded, children
/// count), its window (title, children count), the app (windows count, focused window, focused element), and
/// the 10 siblings nearest the target (role, subrole, and the value of static text or else the title).
/// Values are read only for value-carrying, non-text-entry roles that are known not to be secure. Nothing here
/// is ever printed, logged or sent: the snapshot only feeds `compare`.
public enum ReadBack {
    public static let budgetNs: Int64 = 100_000_000
    public static let maxSiblings = 10
    /// The parent's children are copied up to this many; the target must be among them.
    public static let maxChildren = 64
    /// Strings are cut at this many scalars (at most 200 UTF-16 units reach memory).
    public static let textScalars = 100
    public static let valueRoles: Set<String> = [
        "AXCheckBox", "AXRadioButton", "AXDisclosureTriangle", "AXStaticText", "AXSlider",
    ]

    /// One read: a value, a definite "none" (unsupported / no value), or unknown (failed, timed out, cut).
    public enum Field<T: Equatable & Sendable>: Equatable, Sendable {
        case value(T)
        case missing
        case unknown

        public var isUnknown: Bool { self == .unknown }
    }

    public struct Sibling: Equatable, Sendable {
        public var role: Field<String> = .unknown
        public var subrole: Field<String> = .unknown
        public var text: Field<AXAttrValue> = .unknown

        var isComplete: Bool { !role.isUnknown && !subrole.isUnknown && !text.isUnknown }
    }

    public struct Snapshot: Equatable, Sendable {
        /// A target read after the press returned kAXErrorInvalidUIElement (and only that).
        public internal(set) var targetGone = false
        public internal(set) var role: Field<String> = .unknown
        public internal(set) var subrole: Field<String> = .unknown
        public internal(set) var enabled: Field<AXAttrValue> = .unknown
        /// Read before the press only (P8); `.missing` in after-press snapshots.
        public internal(set) var actions: Field<[String]> = .unknown
        public internal(set) var title: Field<AXAttrValue> = .unknown
        public internal(set) var description: Field<AXAttrValue> = .unknown
        /// LOW-2/LOW-3, before the press only (`.missing` after): help (read only when title and description
        /// give no label), the target's identifier, and its parent's subrole and identifier.
        public internal(set) var help: Field<AXAttrValue> = .missing
        public internal(set) var identifier: Field<String> = .missing
        public internal(set) var parentSubrole: Field<String> = .missing
        public internal(set) var parentIdentifier: Field<String> = .missing
        public internal(set) var value: Field<AXAttrValue> = .unknown
        public internal(set) var selected: Field<AXAttrValue> = .unknown
        public internal(set) var expanded: Field<AXAttrValue> = .unknown
        public internal(set) var childCount: Field<Int> = .unknown
        public internal(set) var windowTitle: Field<AXAttrValue> = .unknown
        public internal(set) var windowChildren: Field<Int> = .unknown
        public internal(set) var windowCount: Field<Int> = .unknown
        public internal(set) var focusedWindow: Field<AXNode> = .unknown
        public internal(set) var focus: Field<AXNode> = .unknown
        /// The parent's children, counted up to `maxChildren + 1` (that value means "more than 64").
        public internal(set) var siblingCount: Field<Int> = .unknown
        public internal(set) var siblings: [Sibling] = []
        /// More siblings than were read, or the target was not among the first 64 children.
        public internal(set) var neighboursCapped = false

        public init() {}

        public var isComplete: Bool {
            let fields = [
                role.isUnknown, subrole.isUnknown, enabled.isUnknown, title.isUnknown, description.isUnknown,
                value.isUnknown, selected.isUnknown, expanded.isUnknown, childCount.isUnknown,
                windowTitle.isUnknown, windowChildren.isUnknown, windowCount.isUnknown,
                focusedWindow.isUnknown,
                focus.isUnknown, siblingCount.isUnknown,
            ]
            return !fields.contains(true) && !neighboursCapped && siblings.allSatisfy(\.isComplete)
        }
    }

    /// LOW-2 red stub.
    public static func label(_ shot: Snapshot) -> String? { nil }

    /// LOW-3 red stub.
    public static func isWindowControl(_ shot: Snapshot) -> Bool { false }

    public enum Verdict: Equatable, Sendable {
        case changed
        case same(complete: Bool)
    }

    /// Whether a value may be read: a value-carrying role that is known, and a subrole known not to be secure.
    public static func mayReadValue(role: Field<String>, subrole: Field<String>) -> Bool {
        guard case .value(let role) = role, valueRoles.contains(role) else { return false }
        switch subrole {
        case .unknown: return false
        case .missing: return !SecureGuard.isSecure(role: role, subrole: nil)
        case .value(let subrole): return !SecureGuard.isSecure(role: role, subrole: subrole)
        }
    }

    /// `before` is the snapshot taken before the press, `after` one taken after it. A field counts only when
    /// both sides are known; focus moving onto the target itself never counts.
    public static func compare(_ before: Snapshot, _ after: Snapshot, target: AXNode) -> Verdict {
        if after.targetGone { return .changed }
        let a = before
        let b = after
        let moved =
            differs(a.role, b.role) || differs(a.subrole, b.subrole) || differs(a.enabled, b.enabled)
            || differs(a.title, b.title) || differs(a.description, b.description) || differs(a.value, b.value)
            || differs(a.selected, b.selected) || differs(a.expanded, b.expanded)
            || differs(a.childCount, b.childCount) || differs(a.windowTitle, b.windowTitle)
            || differs(a.windowChildren, b.windowChildren) || differs(a.windowCount, b.windowCount)
            || differs(a.focusedWindow, b.focusedWindow) || differs(a.siblingCount, b.siblingCount)
            || zip(a.siblings, b.siblings).contains { x, y in
                differs(x.role, y.role) || differs(x.subrole, y.subrole) || differs(x.text, y.text)
            }
        if moved { return .changed }
        if differs(a.focus, b.focus) && b.focus != .value(target) { return .changed }
        return .same(complete: a.isComplete && b.isComplete)
    }

    static func differs<T>(_ lhs: Field<T>, _ rhs: Field<T>) -> Bool {
        !lhs.isUnknown && !rhs.isUnknown && lhs != rhs
    }

    /// One snapshot of `target` in app `pid`. `isCancelled` (the stop latch, Live) and the budget are checked
    /// before every IPC call.
    public static func take<Backend: AXPressBackend>(
        _ target: AXNode, pid: Int32, backend: Backend, withActions: Bool, nowNs: @escaping () -> Int64,
        isCancelled: @escaping () -> Bool
    ) -> Snapshot {
        let reader = ReadBackReader(
            backend: backend, deadline: nowNs() + budgetNs, nowNs: nowNs, isCancelled: isCancelled)
        var shot = Snapshot()
        if !withActions { shot.actions = .missing }
        reader.readTarget(target, into: &shot, withActions: withActions)
        if shot.targetGone { return shot }
        reader.readWindow(of: target, into: &shot)
        reader.readApp(pid: pid, into: &shot)
        reader.readNeighbours(of: target, into: &shot)
        return shot
    }
}
