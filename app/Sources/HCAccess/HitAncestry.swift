import Foundation

/// vision-p2 (ADR 0076, protocol v1.16): the Return structure facts for one hit-tested element (computer use),
/// from its ancestor chain, with exactly the observation walk's rules (`AXRoles`: F137 container, F186 `in_web`
/// and default button, ADR 0072 search landmark, toolbar and autocomplete). Pure: the reads come in.
public struct HitAncestryFacts: Equatable, Sendable {
    public var inWeb: Bool?
    public var container: WalkContainer?
    public var inSearch: Bool?
    public var inToolbar: Bool?
    public var defaultButton: Bool?
    public var autocomplete: Bool?

    public init(
        inWeb: Bool?, container: WalkContainer?, inSearch: Bool?, inToolbar: Bool?, defaultButton: Bool?,
        autocomplete: Bool?
    ) {
        self.inWeb = inWeb
        self.container = container
        self.inSearch = inSearch
        self.inToolbar = inToolbar
        self.defaultButton = defaultButton
        self.autocomplete = autocomplete
    }
}

/// One node's reads: its raw role, its subrole read, and (for a root window only) its default-button read.
public struct AncestorReads: Equatable, Sendable {
    public var role: String?
    public var subrole: AXAttrValue?
    public var defaultButton: AXAttrValue?

    public init(role: String?, subrole: AXAttrValue?, defaultButton: AXAttrValue? = nil) {
        self.role = role
        self.subrole = subrole
        self.defaultButton = defaultButton
    }
}

public enum HitAncestry {
    public static let maxDepth = 32
    static let windowRole = "AXWindow"

    /// `chain` is the element first, then each parent up to its window (when the walk reached it). A chain that
    /// never reached an `AXWindow` leaves the inherited facts unknown (nil) unless a node itself decides them
    /// (a web area, a search landmark or a toolbar is still seen), and the container and default button nil.
    public static func facts(
        chain: [AncestorReads], secure: Bool, read: (AXAttr) -> AXAttrValue?
    ) -> HitAncestryFacts {
        let top = Array(chain.prefix(maxDepth).reversed())
        let rooted = top.first?.role == windowRole
        var inWeb: Bool? = rooted ? false : nil
        var inSearch: Bool? = rooted ? false : nil
        var inToolbar: Bool? = rooted ? false : nil
        var container: WalkContainer = .dialog
        for (depth, node) in top.enumerated() {
            let root = rooted && depth == 0
            inWeb = AXRoles.inWeb(rawRole: node.role, inherited: root ? false : inWeb)
            inSearch = AXRoles.inSearch(
                rawRole: node.role, subrole: node.subrole, inherited: root ? false : inSearch)
            inToolbar = AXRoles.inToolbar(rawRole: node.role, inherited: root ? false : inToolbar)
            container = AXRoles.container(
                role: node.role, subrole: node.subrole, depth: root ? 0 : max(1, depth), inherited: container)
        }
        let button = rooted ? AXRoles.defaultButton(top.first?.defaultButton) : nil
        return HitAncestryFacts(
            inWeb: inWeb, container: rooted ? container : nil, inSearch: inSearch, inToolbar: inToolbar,
            defaultButton: button,
            autocomplete: autocomplete(role: chain.first?.role, secure: secure, read: read))
    }

    /// The walk's autocomplete rule for one text element (`WalkReturnFacts.readAutocomplete`).
    public static func autocomplete(role: String?, secure: Bool, read: (AXAttr) -> AXAttrValue?) -> Bool? {
        guard !secure, let role else { return secure ? nil : false }
        guard AXRoles.text.contains(role) else { return false }
        guard let complete = read(.autocompleteValue) else { return nil }
        if case .string(let token) = complete, AXRoles.autocompleteTokens.contains(token) { return true }
        guard let popup = read(.hasPopup) else { return nil }
        switch popup {
        case .bool(true), .number(1): break
        default: return false
        }
        guard let kind = read(.popupValue) else { return nil }
        return kind == .string("listbox")
    }
}
