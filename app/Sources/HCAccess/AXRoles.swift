/// Role sets the walk uses. Raw AX role strings; the brain maps them to short aliases.
enum AXRoles {
    static let secure = "AXSecureTextField"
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

    /// Roles that receive `near` when unlabelled (secure fields receive it but never give it).
    static let wantsNear: Set<String> = pressable.union(text).union([secure])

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
