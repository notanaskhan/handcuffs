import Foundation
import HCProtocol

/// What the classifier counts in one walk (F065, contract "Classification").
public struct ShapeMeasure: Equatable, Sendable {
    public var rows: Int
    /// Pressable rows plus editable text rows.
    public var actionable: Int
    /// Rows with a non-empty label.
    public var named: Int
    /// An editable `AXTextArea` of at least 200 × 100 pt with an empty value (finding 14).
    public var blindEditor: Bool
    /// Failed reads, or a walk cut by its budget or a timeout.
    public var degraded: Bool

    public init(rows: Int, actionable: Int, named: Int, blindEditor: Bool = false, degraded: Bool = false) {
        self.rows = rows
        self.actionable = actionable
        self.named = named
        self.blindEditor = blindEditor
        self.degraded = degraded
    }
}

/// The Electron capability classifier: pure, over a `WalkResult` (ADR 0017 has the thresholds' origin).
public enum ElectronShape {
    public static let richRows = 40
    public static let richActionable = 10
    /// `named / rows ≥ 1/4`, compared in integers.
    public static let namedQuarters = 1
    public static let editorMinWidth = 200
    public static let editorMinHeight = 100
    public static let growthRows = 20

    public static func measure(_ walk: WalkResult) -> ShapeMeasure {
        var measure = ShapeMeasure(rows: walk.rows.count, actionable: 0, named: 0)
        for row in walk.rows {
            let editable = row.flags.contains(.editable)
            if AXRoles.pressable.contains(row.role) || (AXRoles.text.contains(row.role) && editable) {
                measure.actionable += 1
            }
            if let label = row.label, !label.isEmpty, !row.secure { measure.named += 1 }
            if isBlindEditor(row) { measure.blindEditor = true }
        }
        let cut = walk.truncated && (walk.reason == .budget || walk.reason == .timeout)
        measure.degraded = walk.errors > 0 || cut
        return measure
    }

    public static func classify(_ walk: WalkResult) -> ObservationCapability {
        classify(measure(walk))
    }

    public static func classify(_ measure: ShapeMeasure) -> ObservationCapability {
        let namedEnough = measure.rows > 0 && measure.named * 4 >= measure.rows * namedQuarters
        if measure.rows >= richRows, measure.actionable >= richActionable, namedEnough, !measure.blindEditor,
            !measure.degraded
        {
            return .axRich
        }
        if measure.rows < richRows, measure.actionable < richActionable { return .opaque }
        return .axPartial
    }

    /// `rows ≥ max(2 × baseline, baseline + 20)`.
    public static func grew(baselineRows: Int, rows: Int) -> Bool {
        rows >= max(2 * baselineRows, baselineRows + growthRows)
    }

    static func isBlindEditor(_ row: WalkRow) -> Bool {
        guard !row.secure, row.role == "AXTextArea", row.flags.contains(.editable) else { return false }
        guard row.frame.w >= editorMinWidth, row.frame.h >= editorMinHeight else { return false }
        return row.value?.isEmpty ?? true
    }
}
