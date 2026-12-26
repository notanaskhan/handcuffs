import Foundation

/// Live map (docs/engine/plan.md § 10.1): one element's facts from one batched read (never its value; the
/// value is a separate read that callers make only after checking the role is not a secure field).
public struct MapRead: Equatable, Sendable {
    public enum Status: Equatable, Sendable {
        case ok
        /// `kAXErrorInvalidUIElement`: the element is gone; drop it.
        case invalid
        /// `kAXErrorCannotComplete`: messaging failed (timeout, busy app); keep the old map, mark it stale.
        case cannotComplete
    }

    public var status: Status
    public var role: String?
    public var subrole: String?
    public var title: String?
    public var description: String?
    public var frame: AXRect?
    public var enabled: Bool?
    public var focused: Bool?
    public var selected: Bool?
    public var expanded: Bool?
    public var url: String?

    public init(
        status: Status = .ok, role: String? = nil, subrole: String? = nil, title: String? = nil,
        description: String? = nil, frame: AXRect? = nil, enabled: Bool? = nil, focused: Bool? = nil,
        selected: Bool? = nil, expanded: Bool? = nil, url: String? = nil
    ) {
        self.status = status
        self.role = role
        self.subrole = subrole
        self.title = title
        self.description = description
        self.frame = frame
        self.enabled = enabled
        self.focused = focused
        self.selected = selected
        self.expanded = expanded
        self.url = url
    }

    public static let gone = MapRead(status: .invalid)
    public static let busy = MapRead(status: .cannotComplete)

    /// A password field (role or subrole): its value is never read.
    public var secure: Bool { role == "AXSecureTextField" || subrole == "AXSecureTextField" }
}

/// The search keys of `AXUIElementsForSearchPredicate` the map uses (§ 10.1's passes).
public enum MapSearchKey: String, Sendable, CaseIterable {
    case button = "AXButtonSearchKey"
    case link = "AXLinkSearchKey"
    case control = "AXControlSearchKey"
    case textField = "AXTextFieldSearchKey"
    case anyType = "AXAnyTypeSearchKey"
    /// v1.26 Lists: visible static texts (prices, titles); results are filtered by role anyway.
    case staticText = "AXStaticTextSearchKey"
    /// v1.29 frames: Chromium answers with each embedded frame's own AXWebArea.
    case frame = "AXFrameSearchKey"
}

/// The seam the live map reads through: every call is one IPC to the target app (except `setGlobalTimeout`).
/// The real implementation is `RealMapAX`; tests use fakes. Read-only: nothing here acts on the app.
public protocol MapAX: Sendable {
    /// Sets the messaging timeout on the system-wide element (§ 10.1 Must: covers every element we read).
    func setGlobalTimeout(_ seconds: Double)
    /// The app element (no IPC).
    func application(pid: Int32) -> AXNode
    /// The app's role read (wakes Chromium's basic accessibility); false when the app didn't answer.
    func wake(_ app: AXNode) -> Bool
    /// The app's focused window, else its main window.
    func focusedWindow(_ app: AXNode) -> AXNode?
    /// One batched read of `node` (`AXUIElementCopyMultipleAttributeValues`), never its value.
    func read(_ node: AXNode) -> MapRead
    /// The value as text (at most `max` characters). Call only after `read` showed a non-secure role.
    func value(_ node: AXNode, max: Int) -> String?
    /// Up to `max` children.
    func children(_ node: AXNode, max: Int) -> [AXNode]?
    func parent(_ node: AXNode) -> AXNode?
    func actions(_ node: AXNode) -> [String]?
    /// `AXUIElementsForSearchPredicate` on `root`; nil when unsupported or failed.
    func search(_ root: AXNode, keys: [MapSearchKey], text: String?, visibleOnly: Bool, limit: Int)
        -> [AXNode]?
    /// The app's focused element.
    func focused(_ app: AXNode) -> AXNode?
    /// The web area's page load progress (0...1) when the app reports one.
    func loadingProgress(_ area: AXNode) -> Double?
    /// v1.28 forms: one more attribute as text (a string, a number, a boolean as "1" / "0", a range as
    /// "location,length"; at most `max` characters), or nil. Never on a secure field: callers check `read`.
    func attribute(_ node: AXNode, _ name: String, max: Int) -> String?
    /// Whether the web area says it is still loading (`AXElementBusy` true or `AXLoaded` false).
    func busy(_ area: AXNode) -> Bool
    /// v1.29 native map: the app's menu bar (`AXMenuBar`), or nil.
    func menuBar(_ app: AXNode) -> AXNode?
    /// v1.29 native map: how many values an array attribute holds (`AXRows`), without reading them; nil when
    /// unsupported.
    func count(_ node: AXNode, _ name: String) -> Int?
    /// v1.29 native map: an element-array attribute (`AXVisibleRows`), at most `max`; nil when unsupported.
    func nodes(_ node: AXNode, _ name: String, max: Int) -> [AXNode]?
}

extension MapAX {
    public func attribute(_ node: AXNode, _ name: String, max: Int) -> String? { nil }
    public func menuBar(_ app: AXNode) -> AXNode? { nil }
    public func count(_ node: AXNode, _ name: String) -> Int? { nil }
    public func nodes(_ node: AXNode, _ name: String, max: Int) -> [AXNode]? { nil }
}
