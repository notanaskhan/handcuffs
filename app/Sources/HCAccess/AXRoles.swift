/// Role sets the walk uses. Raw AX role strings; the brain maps them to short aliases.
enum AXRoles {
    static let staticText = "AXStaticText"
    static let unknown = "AXUnknown"

    /// Layout containers: not emitted without a label, but their children are walked.
    static let structural: Set<String> = ["AXGroup", "AXScrollArea", "AXSplitGroup", "AXLayoutArea"]

    static let pressable: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXMenuItem", "AXLink",
        "AXDisclosureTriangle",
    ]

    /// Text roles: `editable` when their value is settable.
    static let text: Set<String> = ["AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"]

    /// Roles that receive `near` when unlabelled.
    static let receivesNear: Set<String> = pressable.union(text)

    /// Whether an unlabelled row receives `near`. Secure rows never do, whatever their role (F024): that
    /// covers secure-subrole text fields and pressables whose subrole read failed.
    static func wantsNear(_ role: String, secure: Bool) -> Bool {
        !secure && receivesNear.contains(role)
    }

    static let toggles: Set<String> = ["AXCheckBox", "AXRadioButton"]
    static let slider = "AXSlider"

    /// Roles whose value is read. Anything else never has `value` requested.
    static let carriesValue: Set<String> = text.union(toggles).union([slider, staticText])

    /// `^[A-Za-z]{1,64}$`, else `AXUnknown`.
    static func normalized(_ role: String) -> String {
        let scalars = role.unicodeScalars
        let valid =
            (1...64).contains(scalars.count)
            && scalars.allSatisfy { ("a"..."z").contains($0) || ("A"..."Z").contains($0) }
        return valid ? role : unknown
    }
}
