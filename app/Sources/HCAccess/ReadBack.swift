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
                windowTitle.isUnknown, windowChildren.isUnknown, windowCount.isUnknown, focusedWindow.isUnknown,
                focus.isUnknown, siblingCount.isUnknown,
            ]
            return !fields.contains(true) && !neighboursCapped && siblings.allSatisfy(\.isComplete)
        }
    }

    public enum Verdict: Equatable, Sendable {
        case changed
        case same(complete: Bool)
    }

    /// F057 red stub: the real rule lands with the implementation.
    public static func mayReadValue(role: Field<String>, subrole: Field<String>) -> Bool { false }

    /// F057 red stub.
    public static func compare(_ before: Snapshot, _ after: Snapshot, target: AXNode) -> Verdict {
        .same(complete: false)
    }

    /// F057 red stub: reads nothing.
    public static func take<Backend: AXPressBackend>(
        _ target: AXNode, pid: Int32, backend: Backend, withActions: Bool, nowNs: @escaping () -> Int64,
        isCancelled: @escaping () -> Bool
    ) -> Snapshot {
        Snapshot()
    }
}
