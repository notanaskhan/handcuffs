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

    /// Web-content dialog subroles (ARIA `dialog` / `alertdialog`), as WebKit and Chromium report them.
    static let webDialogSubroles: Set<String> = ["AXApplicationDialog", "AXApplicationAlertDialog"]

    /// F137 (ADR 0025): a node's nearest modal container, from the role and subrole reads the walk already
    /// made. A root (depth 0) is `none` only when it is an `AXWindow` whose subrole is exactly
    /// `AXStandardWindow`; any other root is a dialog (fail closed). Deeper nodes inherit unless they are a
    /// sheet, a popover or a web dialog themselves.
    static func container(
        role: String?, subrole: AXAttrValue?, depth: Int, inherited: WalkContainer
    ) -> WalkContainer {
        let sub: String? = if case .string(let text)? = subrole { text } else { nil }
        if role == "AXSheet" { return .sheet }
        if role == "AXPopover" { return .popover }
        if let sub, webDialogSubroles.contains(sub) { return .dialog }
        if depth == 0 { return role == "AXWindow" && sub == "AXStandardWindow" ? .none : .dialog }
        return inherited
    }

    static let webArea = "AXWebArea"
    /// F186 Rev 4: SwiftUI's hosting view (an `AXGroup` with this subrole, probed on macOS 27.2.1).
    static let hostingView = "AXHostingView"

    /// F186 (ADR 0052): whether a node is under (or is) a web area. True is inherited whatever lies below; a
    /// raw role that isn't a valid role string makes the node and its subtree unknown (nil) unless already
    /// inside the web. A root window starts from `inherited: false`.
    static func inWeb(rawRole: String?, inherited: Bool?) -> Bool? {
        if inherited == true { return true }
        guard let rawRole, normalized(rawRole) == rawRole else { return nil }
        if rawRole == webArea { return true }
        return inherited
    }

    /// F186 Rev 3: a window's default-button read: none (`.missing`) is false, one element is true, a failed
    /// read (nil) or any other value is unknown (nil).
    static func defaultButton(_ value: AXAttrValue?) -> Bool? {
        switch value {
        case .missing?: false
        case .nodes(let nodes)? where !nodes.isEmpty: true
        default: nil
        }
    }

    /// F186: the subrole the wire carries: the read's string when it is a valid role string, else nil.
    static func wireSubrole(_ subrole: AXAttrValue?) -> String? {
        guard case .string(let text)? = subrole, normalized(text) == text else { return nil }
        return text
    }

    /// `^[A-Za-z]{1,64}$`, else `AXUnknown`.
    static func normalized(_ role: String) -> String {
        let scalars = role.unicodeScalars
        let valid =
            (1...64).contains(scalars.count)
            && scalars.allSatisfy { ("a"..."z").contains($0) || ("A"..."Z").contains($0) }
        return valid ? role : unknown
    }
}
