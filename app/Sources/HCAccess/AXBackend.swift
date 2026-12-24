import Foundation

/// The attributes the walk may read. `focused` (an element's own `AXFocused`) is not read for the flag: apps
/// report it on many elements at once (fix-focus-flag); the flag follows `AXBackend.focusedElement`.
/// Closed on purpose: no text-content attributes
/// (no selected text, no ranges), so the walk can never pull more user text than a row needs.
/// F023 adds element-list attributes only: `visibleChildren` (lists, grids) and `header` (tables, outlines,
/// columns). The frame is two attributes, `position` and `size`, so each is one IPC call behind its own
/// budget check (AX has no single frame attribute).
public enum AXAttr: String, CaseIterable, Sendable {
    case role, subrole, title, description, help, value, position, size
    case enabled, focused, selected, expanded, children, visibleRows
    case visibleChildren, header
    /// F186 Rev 3: a window's `kAXDefaultButtonAttribute` (an element, never text); read once per root window.
    case defaultButton
    /// return-smart (protocol v1.14): a text row's combobox structure. `AXAutocompleteValue` (ARIA
    /// `aria-autocomplete`), `AXHasPopup` and `AXPopupValue` (`aria-haspopup`); short tokens, never text.
    case autocompleteValue, hasPopup, popupValue
    /// v0.2 (assistant site): a web area's `kAXURLAttribute` (a CFURL, read as its string); the client keeps
    /// only the host.
    case url
}

/// Up to `maxChildren` elements of an element-array attribute, plus how many the attribute holds in total
/// (from the separate count call). `total > nodes.count` means the list was cut (F023 Rev 2.1: `.cap`).
struct AXNodeList: Equatable, Sendable {
    var nodes: [AXNode]
    var total: Int
}

/// A rectangle as the backend reports it, before clamping (may be NaN, infinite or huge).
public struct AXRect: Equatable, Sendable {
    public var x: Double
    public var y: Double
    public var width: Double
    public var height: Double

    public init(x: Double, y: Double, width: Double, height: Double) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }
}

/// One attribute's value. `.missing` is "unsupported or no value" (kAXErrorAttributeUnsupported,
/// kAXErrorNoValue): not an error. A failed call is a thrown error instead.
public enum AXAttrValue: Equatable, Sendable {
    case missing
    case string(String)
    case bool(Bool)
    case number(Double)
    /// `position`: the top-left corner (may be NaN, infinite or huge).
    case point(Double, Double)
    /// `size`: width and height (may be NaN, infinite, negative or huge).
    case size(Double, Double)
    case nodes([AXNode])
}

/// What a backend stores inside an `AXNode`. Equality and hashing identify the UI element.
public protocol AXNodeHandle: Hashable, Sendable {}

extension AXNodeHandle {
    fileprivate func isSame(as other: any AXNodeHandle) -> Bool {
        (other as? Self) == self
    }
}

/// An opaque handle to one accessibility element. Only the backend that made it can look inside.
public struct AXNode: Hashable, Sendable {
    private let handle: any AXNodeHandle

    public init(_ handle: some AXNodeHandle) {
        self.handle = handle
    }

    /// The backend's own handle, if this node came from that backend.
    public func handle<Handle: AXNodeHandle>(as type: Handle.Type) -> Handle? {
        handle as? Handle
    }

    public static func == (lhs: AXNode, rhs: AXNode) -> Bool {
        lhs.handle.isSame(as: rhs.handle)
    }

    public func hash(into hasher: inout Hasher) {
        hasher.combine(ObjectIdentifier(type(of: handle)))
        handle.hash(into: &hasher)
    }
}

/// A failed accessibility call (anything other than success / unsupported / no value).
public struct AXBackendError: Error, Equatable, Sendable {
    /// `kAXErrorCannotComplete`: messaging failed, usually the per-element timeout expired (a hung app); a
    /// dead app returns it too. The walk stops on the first one either way (F023 Rev 2 item 3).
    /// https://developer.apple.com/documentation/applicationservices/axerror/cannotcomplete
    public static let cannotComplete: Int32 = -25_204

    public let code: Int32

    public init(code: Int32) {
        self.code = code
    }

    /// The call timed out (or the app is gone): stop reading this app.
    public var isTimeout: Bool { code == Self.cannotComplete }
}

/// The narrow seam the walk uses. The real implementation talks to the AX API; tests use a fake from the
/// HCAccessTestSupport target. Read-only: nothing here sets an attribute or performs an action (the
/// messaging timeout is a property of our own element reference, not of the app).
///
/// **Every method except `application` makes exactly one IPC call to the app**, so the walker's budget
/// check before each call bounds the walk to budget + one call (F023 Rev 2 item 2, evaluator fix).
public protocol AXBackend {
    /// The app element for `pid`. Makes no call to the app.
    func application(pid: pid_t) -> AXNode
    /// Sets this element reference's messaging timeout (AXUIElementSetMessagingTimeout is per element, not
    /// per app). The walker calls it on every element before that element's first read.
    func setTimeout(_ node: AXNode, seconds: Double) throws
    /// How many windows the app reports; nil when unsupported.
    func rootWindowCount(of app: AXNode) throws -> Int?
    /// Up to `max` of the app's windows, in the order the app reports them; nil when unsupported.
    func rootWindows(of app: AXNode, max: Int) throws -> [AXNode]?
    /// The app element's `kAXFocusedUIElementAttribute`; nil when there is none. The walk flags `focused`
    /// on this element only (an element's own `AXFocused` can be true on many at once), and the act path's
    /// per-key focus check reads the same attribute (fix-focus-flag).
    func focusedElement(of app: AXNode) throws -> AXNode?
    /// How many elements an element-array attribute holds; nil when unsupported or empty.
    func attributeCount(_ node: AXNode, _ name: AXAttr) throws -> Int?
    /// One attribute. Returns `.missing` when unsupported or empty; throws when the call fails. A string is
    /// cut at the backend so that at most `2 * maxScalars` UTF-16 units (≥ `maxScalars` scalars) are ever
    /// bridged; the walker caps it to `maxScalars` scalars.
    func attribute(_ node: AXNode, _ name: AXAttr, maxScalars: Int) throws -> AXAttrValue
    /// The first `max` (or fewer) elements of an element-array attribute (children, visible rows, visible
    /// children); nil when unsupported or empty.
    func attributeValues(_ node: AXNode, _ name: AXAttr, max: Int) throws -> [AXNode]?
    /// Whether the attribute can be set (used for `editable`).
    func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool
}
