/// The one place that decides whether a node is secure and whether its value may be requested (F024).
///
/// Secure rows keep their label (title > description > help, e.g. "Password"): the planner needs to know a
/// password field exists. They never carry a value or near text, never act as near text for other rows, and
/// never get `editable`; their subtree is never walked (ADR 0006).
///
/// Matching is exact: AX roles and subroles are fixed constants, so case or whitespace variants of
/// `AXSecureTextField` are not secure. Such variants are not value-carrying roles either, so the walk never
/// reads their value.
public enum SecureGuard {
    public static let secureRole = "AXSecureTextField"

    /// Role or subrole is exactly `AXSecureTextField`.
    public static func isSecure(role: String?, subrole: String?) -> Bool {
        role == secureRole || subrole == secureRole
    }

    /// Whether the node must be handled as secure: a secure role or subrole, or anything that could hide one
    /// (a read that threw, a value that was not read, a subrole that is not a string). Fails closed.
    /// A role that is `.missing` or not a string is not secure by itself (the node gets no row anyway).
    public static func treatAsSecure(
        role: AXAttrValue?, subrole: AXAttrValue?, roleError: Bool, subroleError: Bool
    ) -> Bool {
        if roleError || subroleError { return true }
        guard let role, let subrole else { return true }
        let subroleText: String?
        switch subrole {
        case .missing: subroleText = nil
        case .string(let text): subroleText = text
        default: return true
        }
        let roleText: String? = if case .string(let text) = role { text } else { nil }
        return isSecure(role: roleText, subrole: subroleText)
    }

    /// The only gate in front of a `.value` request. Takes the raw role and subrole read results (nil when
    /// not read) and whether each read threw. True only for a readable string role that is not secure.
    public static func mayRequestValue(
        role: AXAttrValue?, subrole: AXAttrValue?, roleError: Bool, subroleError: Bool
    ) -> Bool {
        guard case .string? = role else { return false }
        return !treatAsSecure(role: role, subrole: subrole, roleError: roleError, subroleError: subroleError)
    }
}
