/// A clamped integer frame, matching the schema's `rect` (coordinates ±1,000,000, sizes 0…1,000,000).
public struct WalkFrame: Equatable, Sendable {
    public var x: Int
    public var y: Int
    public var w: Int
    public var h: Int

    public init(x: Int, y: Int, w: Int, h: Int) {
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }

    public static let zero = WalkFrame(x: 0, y: 0, w: 0, h: 0)
}

/// Row flags, in the schema's order. `offscreen` arrives with F023.
public enum WalkFlag: String, CaseIterable, Sendable {
    case enabled, focused, editable, selected, expanded
}

/// One emitted element. Roles are raw AX roles; the brain applies short aliases.
/// Refs, fingerprints and the wire mapping arrive with F024/F025.
public struct WalkRow: Equatable, Sendable {
    public var role: String
    public var label: String?
    public var value: String?
    public var near: String?
    public var frame: WalkFrame
    public var flags: [WalkFlag]
    /// Role or subrole is `AXSecureTextField`, or either could not be read. A secure row never has a value.
    public var secure: Bool

    public init(
        role: String, label: String? = nil, value: String? = nil, near: String? = nil,
        frame: WalkFrame = .zero, flags: [WalkFlag] = [], secure: Bool = false
    ) {
        self.role = role
        self.label = label
        self.value = value
        self.near = near
        self.frame = frame
        self.flags = flags
        self.secure = secure
    }
}

/// The walk's output. `errors` counts failed backend calls; `truncated` is set when any bound was hit.
/// `secureChildrenSkipped` counts direct children of secure (or unverifiable) nodes left unwalked.
public struct WalkResult: Equatable, Sendable {
    public var rows: [WalkRow]
    public var truncated: Bool
    public var errors: Int
    public var secureChildrenSkipped: Int

    public init(
        rows: [WalkRow] = [], truncated: Bool = false, errors: Int = 0, secureChildrenSkipped: Int = 0
    ) {
        self.rows = rows
        self.truncated = truncated
        self.errors = errors
        self.secureChildrenSkipped = secureChildrenSkipped
    }
}

/// Walk bounds (contract F022 Rev 2 items 6 and 7).
public struct WalkLimits: Equatable, Sendable {
    public var maxRows = 400
    public var maxVisits = 5_000
    public var maxDepth = 64

    public init() {}
}
