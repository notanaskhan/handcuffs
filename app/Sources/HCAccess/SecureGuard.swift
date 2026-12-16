import Foundation

/// The one place that decides whether a node is secure and whether its value may be requested (F024).
///
/// Secure rows keep their label (title > description > help, e.g. "Password"): the planner needs to know a
/// password field exists. They never carry a value or near text, never act as near text for other rows, and
/// never get `editable`; their subtree is never walked (ADR 0006).
///
/// Matching fails closed on variants: whitespace and control characters are trimmed and case is ignored,
/// for role and subrole alike, so `axsecuretextfield` or ` AXSecureTextField\n` is secure too.
public enum SecureGuard {
    public static let secureRole = "AXSecureTextField"

    /// Role or subrole is `AXSecureTextField`, ignoring case and surrounding whitespace/control characters.
    public static func isSecure(role: String?, subrole: String?) -> Bool {
        matches(role) || matches(subrole)
    }

    private static func matches(_ text: String?) -> Bool {
        guard let text else { return false }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines.union(.controlCharacters))
        return trimmed.caseInsensitiveCompare(secureRole) == .orderedSame
    }

    /// Whether the node must be handled as secure: a secure role or subrole, or anything that could hide one
    /// (a read that threw, a value that was not read, a role that is `.missing` or not a string, a subrole
    /// that is not a string). Fails closed: such a node gets no value and its subtree is sealed.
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
        guard case .string(let roleText) = role else { return true }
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
