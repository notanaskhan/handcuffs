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

/// A clamped integer point: a root window's origin, which fingerprint frames are made relative to (F025).
public struct WalkPoint: Equatable, Sendable {
    public var x: Int
    public var y: Int

    public init(x: Int, y: Int) {
        self.x = x
        self.y = y
    }
}

/// Row flags, in the schema's order. `offscreen` arrives with F023.
public enum WalkFlag: String, CaseIterable, Sendable {
    case enabled, focused, editable, selected, expanded
}

/// F137 (ADR 0025): the nearest modal container above a row (the row itself included).
public enum WalkContainer: String, Sendable {
    case none, sheet, dialog, popover
}

/// One emitted element. Roles are raw AX roles; the brain applies short aliases.
/// Refs and fingerprints come from `ObservationRows.elements(from:)` (F025, ADR 0008).
public struct WalkRow: Equatable, Sendable {
    public var role: String
    public var label: String?
    public var value: String?
    public var near: String?
    public var frame: WalkFrame
    public var flags: [WalkFlag]
    /// Role or subrole is `AXSecureTextField`, or either could not be read. A secure row never has a value.
    public var secure: Bool
    /// False when the frame was missing or unreadable (`frame` is then `.zero`).
    public var framePresent = true
    /// From the window's first child down to this row; empty for a window (F025, ADR 0008).
    public var axPath: [AXPathStep] = []
    /// The root window's origin, when its frame was readable.
    public var windowOrigin: WalkPoint?
    /// The root window's label (title > description > help, from the window's own label reads); nil when
    /// it has none. The fingerprint's window discriminator (ADR 0008).
    public var windowTitle: String?
    /// For an unlabelled, valueless, non-secure `AXRow`/`AXCell`: the text of the first non-secure static
    /// text row walked inside it (already capped by that row's own read). Its fingerprint content input.
    public var childText: String?
    /// The nearest modal container (F137). The walker always sets it; a row built elsewhere is modal (fail
    /// closed), never `none`.
    public var container: WalkContainer = .dialog
    /// F186: the raw AX subrole when it is a valid role string (`AXRoles.normalized` leaves it unchanged); nil
    /// when missing, not a string, invalid, over the cap or unreadable. Not a fingerprint input.
    public var subrole: String?
    /// F186: under an `AXWebArea` (the web area itself included): true; outside, with every ancestor's role
    /// verified: false; nil when an ancestor's role couldn't be verified. Not a fingerprint input.
    public var inWeb: Bool?
    /// F186 Rev 3: the root window has a default button (true: AppKit fires it on Return before the focused
    /// field sees the key), none (false), or the read failed or gave something else (nil). Not a fingerprint input.
    public var windowDefaultButton: Bool?
    /// return-smart (ADR 0072): under an `AXLandmarkSearch` / an `AXToolbar` (inherited like `inWeb`; nil
    /// when an ancestor's role couldn't be verified), and a text row's suggestion-list structure
    /// (`AXAutocompleteValue` list/both/inline, or `AXHasPopup` with `AXPopupValue` listbox; false for
    /// non-text rows; nil for secure rows or a failed read). None is a fingerprint input.
    public var inSearch: Bool?
    public var inToolbar: Bool?
    public var autocomplete: Bool?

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

/// Why a walk is `truncated` (F023). A reason that stopped the walk wins over an earlier non-stopping one.
public enum TruncReason: String, Sendable {
    /// The walk budget ran out (checked before every backend call).
    case budget
    /// A row, child (200 per node) or depth cap cut the walk.
    case cap
    /// A call returned kAXErrorCannotComplete: the app is hung or gone, so the walk stopped.
    case timeout
    /// The visit cap (every entered, rejected or duplicate node, and every fallback candidate) ran out.
    case visitCap
}

/// The walk's output. `errors` counts failed backend calls; `truncated` is set when any bound was hit, and
/// `reason` says which. `secureChildrenSkipped` counts direct children of secure (or unverifiable) nodes left
/// unwalked; `unframedSkipped` counts visibility-fallback candidates skipped for lack of a readable frame.
/// `walkMicros` is the walk's duration on the walk clock (the observation's `walk_us`).
public struct WalkResult: Equatable, Sendable {
    public var rows: [WalkRow]
    public var truncated: Bool
    public var errors: Int
    public var secureChildrenSkipped: Int
    public var reason: TruncReason?
    public var walkMicros: Int
    public var unframedSkipped: Int
    /// F034: the stop latch was set mid-walk; the walk stopped before its next backend call. Never on the
    /// wire: a cancelled walk is not sent at all.
    public var cancelled: Bool
    /// F049: the element behind each row (`nodes[i]` is `rows[i]`'s), so the act path can find the one row
    /// whose fingerprint matches and act on that element. Never on the wire; not part of equality.
    public var nodes: [AXNode] = []

    public static func == (lhs: WalkResult, rhs: WalkResult) -> Bool {
        lhs.rows == rhs.rows && lhs.truncated == rhs.truncated && lhs.errors == rhs.errors
            && lhs.secureChildrenSkipped == rhs.secureChildrenSkipped && lhs.reason == rhs.reason
            && lhs.walkMicros == rhs.walkMicros && lhs.unframedSkipped == rhs.unframedSkipped
            && lhs.cancelled == rhs.cancelled
    }

    public init(
        rows: [WalkRow] = [], truncated: Bool = false, errors: Int = 0, secureChildrenSkipped: Int = 0,
        reason: TruncReason? = nil, walkMicros: Int = 0, unframedSkipped: Int = 0, cancelled: Bool = false
    ) {
        self.cancelled = cancelled
        self.rows = rows
        self.truncated = truncated
        self.errors = errors
        self.secureChildrenSkipped = secureChildrenSkipped
        self.reason = reason
        self.walkMicros = walkMicros
        self.unframedSkipped = unframedSkipped
    }
}

/// Walk bounds (contract F022 Rev 2 items 6 and 7; F023).
public struct WalkLimits: Equatable, Sendable {
    public var maxRows = 400
    public var maxVisits = 5_000
    public var maxDepth = 64
    /// Children (or visible rows / children, or windows) taken per node.
    public var maxChildren = 200
    /// The whole walk's budget, checked before every backend call.
    public var budget: Duration = .milliseconds(250)
    /// The per-element messaging timeout in seconds. Each backend call is one IPC call with its own budget
    /// check, so the walk ends ≤ `budget` + one call of this length (≤ 250 + 150 ms).
    public var callTimeout = 0.15

    public init() {}

    /// The default per-element timeout, used whenever `callTimeout` is not a finite positive number.
    public static let defaultCallTimeout = 0.15

    /// `callTimeout` if it is finite and positive, else the 0.15 s default. A timeout of 0 would mean the
    /// ~6 s global default (AXUIElement.h), and a negative or non-finite one is illegal, so neither is ever
    /// passed to the backend (F023 security review).
    public var effectiveCallTimeout: Double {
        callTimeout.isFinite && callTimeout > 0 ? callTimeout : Self.defaultCallTimeout
    }
}
