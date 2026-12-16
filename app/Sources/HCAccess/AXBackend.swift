import Foundation

/// The attributes the walk may read. Closed on purpose: no text-content attributes
/// (no selected text, no ranges), so the walk can never pull more user text than a row needs.
public enum AXAttr: String, CaseIterable, Sendable {
    case role, subrole, title, description, help, value, frame
    case enabled, focused, selected, expanded, children, visibleRows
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
    public let code: Int32

    public init(code: Int32) {
        self.code = code
    }
}

/// The narrow seam the walk uses. The real implementation talks to the AX API; tests use a fake from the
/// HCAccessTestSupport target.
public protocol AXBackend {
    /// The app's windows, in the order the app reports them. Zero windows is not an error.
    func rootWindows(pid: pid_t) throws -> [AXNode]
    /// One attribute. Returns `.missing` when unsupported or empty; throws when the call fails.
    func attribute(_ node: AXNode, _ name: AXAttr) throws -> AXAttrValue
    /// Whether the attribute can be set (used for `editable`).
    func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool
}
