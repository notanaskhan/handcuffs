import Foundation
import HCProtocol

/// Maps walk rows to wire elements (F024). Refs and fingerprints come from the caller (F025).
public enum ObservationRows {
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
            fingerprint: fingerprint, secure: secure)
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
