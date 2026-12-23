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

    /// Window subroles that are a real dialog (an alert or a dialog window; a sheet has its own role).
    static let dialogWindowSubroles: Set<String> = ["AXDialog", "AXSystemDialog"]

    /// F137 (ADR 0025): a node's nearest modal container, from the role and subrole reads the walk already
    /// made. Structure, not vocabulary (music-fixes, human 2026-12-22): a root (depth 0) is a dialog only when
    /// its subrole says so (`AXDialog`, `AXSystemDialog`, exact); a standard, floating or unknown window, or a
    /// subrole that couldn't be read, is a normal window (`none`), so ordinary buttons there just click.
    /// Deeper nodes inherit unless they are a sheet, a popover or a web dialog themselves. The brain still
    /// treats every control of a system prompt process as modal (hc.safety.grant.SYSTEM_PROMPT_APPS).
    static func container(
        role: String?, subrole: AXAttrValue?, depth: Int, inherited: WalkContainer
    ) -> WalkContainer {
        let sub: String? = if case .string(let text)? = subrole { text } else { nil }
        if role == "AXSheet" { return .sheet }
        if role == "AXPopover" { return .popover }
        if let sub, webDialogSubroles.contains(sub) { return .dialog }
        if depth == 0 { return sub.map(dialogWindowSubroles.contains) == true ? .dialog : .none }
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

    /// return-smart (ADR 0071): ARIA `role=search` / `<search>` (Chromium and WebKit) and a toolbar.
    static let landmarkSearch = "AXLandmarkSearch"
    static let toolbar = "AXToolbar"
    /// `AXAutocompleteValue` tokens that mean a suggestion list (ARIA `aria-autocomplete`).
    static let autocompleteTokens: Set<String> = ["list", "both", "inline"]

    /// return-smart: under (or is) a search landmark. Inherited true wins; an invalid raw role is unknown
    /// (nil); otherwise true when the node's own subrole is exactly `AXLandmarkSearch`. Roots start false.
    static func inSearch(rawRole: String?, subrole: AXAttrValue?, inherited: Bool?) -> Bool? {
        if inherited == true { return true }
        guard let rawRole, normalized(rawRole) == rawRole else { return nil }
        if case .string(landmarkSearch)? = subrole { return true }
        return inherited
    }

    /// return-smart: under (or is) an `AXToolbar`; same shape as `inWeb`.
    static func inToolbar(rawRole: String?, inherited: Bool?) -> Bool? {
        if inherited == true { return true }
        guard let rawRole, normalized(rawRole) == rawRole else { return nil }
        if rawRole == toolbar { return true }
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
