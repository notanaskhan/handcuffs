import Foundation
import HCProtocol

/// Maps walk rows to wire elements (F024), with refs and fingerprints (F025).
public enum ObservationRows {
    /// One gen's wire elements: refs `e1…eN` in walk order, each with its fingerprint (F025, ADR 0008).
    public static func elements(from rows: [WalkRow]) -> [Element] {
        rows.enumerated().map { index, row in
            element(
                from: row, ref: "e\(index + 1)", fingerprint: Fingerprint.make(FingerprintInput(row: row)))
        }
    }

    /// The wire element for one row. The raw role is kept (never rewritten to `AXSecureTextField`); the
    /// brain redacts on the `secure` flag. Redaction is enforced here whatever the row holds: a secure
    /// element never carries a value, near text or `editable`.
    public static func element(from row: WalkRow, ref: String, fingerprint: String) -> Element {
        let secure = row.secure
        let flags = row.flags.filter { !(secure && $0 == .editable) }.map(flag)
        return Element(
            ref: ref, role: row.role, label: row.label, value: secure ? nil : row.value,
            near: secure ? nil : row.near,
            frame: Rect(x: row.frame.x, y: row.frame.y, w: row.frame.w, h: row.frame.h), flags: flags,
            fingerprint: fingerprint, secure: secure, container: container(row.container),
            subrole: row.subrole,
            inWeb: row.inWeb, windowDefaultButton: row.windowDefaultButton, inSearch: row.inSearch,
            inToolbar: row.inToolbar, autocomplete: row.autocomplete)
    }

    private static func container(_ container: WalkContainer) -> ElementContainer {
        switch container {
        case .none: .none
        case .sheet: .sheet
        case .dialog: .dialog
        case .popover: .popover
        }
    }

    private static func flag(_ flag: WalkFlag) -> ElementFlag {
        switch flag {
        case .enabled: .enabled
        case .focused: .focused
        case .editable: .editable
        case .selected: .selected
        case .expanded: .expanded
        }
    }
}
