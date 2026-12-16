import Foundation

/// The attributes the walk may read. Closed on purpose: no text-content attributes
/// (no selected text, no ranges), so the walk can never pull more user text than a row needs.
/// F023 adds element-list attributes only: `visibleChildren` (lists, grids) and `header` (tables, outlines,
/// columns).
public enum AXAttr: String, CaseIterable, Sendable {
    case role, subrole, title, description, help, value, frame
    case enabled, focused, selected, expanded, children, visibleRows
    case visibleChildren, header
}

/// Up to `max` elements of an element-array attribute, plus how many the attribute holds in total.
/// `total > nodes.count` means the list was cut (F023 Rev 2.1: always flagged as `.cap`).
public struct AXNodeList: Equatable, Sendable {
    public var nodes: [AXNode]
    public var total: Int

    public init(nodes: [AXNode], total: Int) {
        self.nodes = nodes
        self.total = total
    }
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
    case rect(AXRect)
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
public protocol AXBackend {
    /// The app element for `pid`. Makes no call to the app.
    func application(pid: pid_t) -> AXNode
    /// Sets this element reference's messaging timeout (AXUIElementSetMessagingTimeout is per element, not
    /// per app). The walker calls it on every element before that element's first read.
    func setTimeout(_ node: AXNode, seconds: Double) throws
    /// Up to `max` of the app's windows, in the order the app reports them; nil when unsupported.
    func rootWindows(of app: AXNode, max: Int) throws -> AXNodeList?
    /// One attribute. Returns `.missing` when unsupported or empty; throws when the call fails. A string is
    /// cut at the backend so that at most `2 * maxScalars` UTF-16 units (≥ `maxScalars` scalars) are ever
    /// bridged; the walker caps it to `maxScalars` scalars.
    func attribute(_ node: AXNode, _ name: AXAttr, maxScalars: Int) throws -> AXAttrValue
    /// Up to `max` elements of an element-array attribute (children, visible rows, visible children), plus
    /// the total; nil when unsupported or empty.
    func attributeValues(_ node: AXNode, _ name: AXAttr, max: Int) throws -> AXNodeList?
    /// Whether the attribute can be set (used for `editable`).
    func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool
}
