import HCAccess
import Testing

/// Every F024 test lives in this suite (extended across files), so `swift test --filter HCAccessSecureTests`
/// runs them all. The F022 regressions stay in `HCAccessWalkTests`.
@Suite struct HCAccessSecureTests {}

extension HCAccessSecureTests {
    private static let secure = "AXSecureTextField"

    @Test func isSecureMatchesTheExactRoleOrSubrole() {
        #expect(SecureGuard.isSecure(role: Self.secure, subrole: nil))
        #expect(SecureGuard.isSecure(role: "AXTextField", subrole: Self.secure))
        #expect(SecureGuard.isSecure(role: nil, subrole: Self.secure))
        #expect(!SecureGuard.isSecure(role: "AXTextField", subrole: nil))
        #expect(!SecureGuard.isSecure(role: nil, subrole: nil))
        #expect(!SecureGuard.isSecure(role: "AXTextField", subrole: "AXSearchField"))
    }

    /// (role, subrole, roleError, subroleError, may request value).
    private static let table: [(AXAttrValue?, AXAttrValue?, Bool, Bool, Bool)] = [
        // Plain text field, with and without a subrole: the only cases that may read a value.
        (.string("AXTextField"), .missing, false, false, true),
        (.string("AXTextField"), .string("AXSearchField"), false, false, true),
        (.string("AXStaticText"), .missing, false, false, true),
        // Secure by role or by subrole.
        (.string(secure), .missing, false, false, false),
        (.string(secure), .string(secure), false, false, false),
        (.string("AXTextField"), .string(secure), false, false, false),
        (.string("AXButton"), .string(secure), false, false, false),
        // Either read failed (thrown): fail closed, whatever the other read said.
        (.string("AXTextField"), .missing, true, false, false),
        (.string("AXTextField"), .missing, false, true, false),
        (.string("AXTextField"), nil, false, true, false),
        (nil, .missing, true, false, false),
        (.string("AXButton"), nil, false, true, false),
        // Not read at all (nil without an error flag): fail closed.
        (nil, .missing, false, false, false),
        (.string("AXTextField"), nil, false, false, false),
        // Role missing or not a string: no row, so never a value.
        (.missing, .missing, false, false, false),
        (.missing, .string(secure), false, false, false),
        (.bool(true), .missing, false, false, false),
        (.number(1), .string(secure), false, false, false),
        (.nodes([]), .missing, false, false, false),
        // Subrole not a string: unknown, fail closed.
        (.string("AXTextField"), .bool(true), false, false, false),
        (.string("AXTextField"), .number(0), false, false, false),
        (.string("AXTextField"), .nodes([]), false, false, false),
    ]

    @Test func mayRequestValueTable() {
        for (index, (role, subrole, roleError, subroleError, want)) in Self.table.enumerated() {
            let got = SecureGuard.mayRequestValue(
                role: role, subrole: subrole, roleError: roleError, subroleError: subroleError)
            #expect(got == want, "row \(index): \(String(describing: role)) \(String(describing: subrole))")
        }
    }

    /// Inner invisible or format characters, emoji variation selector, fullwidth, combining accents and
    /// dotted capital I (security re-check): all fold to the secure role.
    static let obfuscated = [
        "AXSecure\u{200B}TextField", "AXSecure\u{200D}TextField", "AXSecure\u{00AD}TextField",
        "AXSecure TextField", "AXSecure\u{0}TextField", "AXSecureTextField\u{FE0F}",
        "\u{FF21}XSecureTextField", "\u{FF21}\u{FF38}\u{FF33}ecureTextField", "AXSe\u{0301}cureTextField",
        "AXSécureTextField", "AXSecureTextF\u{0130}eld",
    ]

    /// Fails closed on variants (security review): whitespace/control characters are trimmed and the
    /// comparison ignores case, for role and subrole alike.
    @Test func caseAndWhitespaceVariantsAreSecure() {
        for variant in [
            "axsecuretextfield", "AXSECURETEXTFIELD", " AXSecureTextField", "AXSecureTextField\n",
            "\tAXSecureTextField\u{0}", "\u{7F}axSecureTextField ",
        ] + Self.obfuscated + ["AX SecureTextField", "AX-Secure-TextField"] {
            #expect(SecureGuard.isSecure(role: variant, subrole: nil), "\(variant)")
            #expect(SecureGuard.isSecure(role: "AXTextField", subrole: variant), "\(variant)")
            #expect(
                !SecureGuard.mayRequestValue(
                    role: .string(variant), subrole: .missing, roleError: false, subroleError: false))
            #expect(
                !SecureGuard.mayRequestValue(
                    role: .string("AXTextField"), subrole: .string(variant), roleError: false,
                    subroleError: false))
        }
        for other in ["AXSecureTextFieldX", "XAXSecureTextField", "AXSecureText", "AXTextField", ""] {
            #expect(!SecureGuard.isSecure(role: other, subrole: other), "\(other)")
        }
    }

    /// A role that is `.missing` or not a string seals the node like a thrown role read (security review).
    @Test func missingOrNonStringRoleIsTreatedAsSecure() {
        for role: AXAttrValue in [.missing, .bool(true), .number(1), .nodes([])] {
            #expect(
                SecureGuard.treatAsSecure(
                    role: role, subrole: .missing, roleError: false, subroleError: false), "\(role)")
        }
        #expect(
            !SecureGuard.treatAsSecure(
                role: .string("AXGroup"), subrole: .missing, roleError: false, subroleError: false))
    }
}
