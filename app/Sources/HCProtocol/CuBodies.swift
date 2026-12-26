// vision-core (protocol v1.15, ADR 0073, docs/design/vision-first.md § 13): `screen`, `hit_test`, `input` and
// their results. Agent-scoped, closed bodies, integers only. Screen text (labels, titles, URLs) is untrusted:
// the reprs leave it out (Redaction.swift) and the brain fences it before any prompt.

/// A point in shot pixels (0...4095).
public struct ShotPoint: Codable, Sendable, Equatable {
    public var x: Int
    public var y: Int

    public init(x: Int, y: Int) {
        self.x = x
        self.y = y
    }
}

public struct ShotRegion: Codable, Sendable, Equatable {
    public var x0: Int
    public var y0: Int
    public var x1: Int
    public var y1: Int

    public init(x0: Int, y0: Int, x1: Int, y1: Int) {
        self.x0 = x0
        self.y0 = y0
        self.x1 = x1
        self.y1 = y1
    }
}

public enum ScreenPurpose: String, Codable, Sendable {
    case turn, zoom, cursor
}

/// brain → client: one capture of the task's display (read-only, no ticket).
public struct ScreenBody: Codable, Sendable, Equatable {
    public var purpose: ScreenPurpose
    @Nullable public var region: ShotRegion?

    public init(purpose: ScreenPurpose, region: ShotRegion?) {
        self.purpose = purpose
        self.region = region
    }
}

public enum ScreenRefusal: String, Codable, Sendable {
    case privateMode = "private_mode"
    case deniedApp = "denied_app"
    case noPermission = "no_permission"
    case failed, stopped
    /// v1.16: a private browsing window is in front (nothing is captured).
    case privateWindow = "private_window"
    // v1.18 file-tools (ADR 0079)
    case offLimits = "off_limits"
    case notFound = "not_found"
    case exists
}

public struct ScreenImage: Codable, Sendable, Equatable {
    public var mediaType: String
    public var data: String

    public init(mediaType: String, data: String) {
        self.mediaType = mediaType
        self.data = data
    }
}

public struct ScreenControl: Codable, Sendable, Equatable {
    public var role: String
    public var label: String
    public var x: Int
    public var y: Int

    public init(role: String, label: String, x: Int, y: Int) {
        self.role = role
        self.label = label
        self.x = x
        self.y = y
    }
}

public struct ScreenFocused: Codable, Sendable, Equatable {
    @Nullable public var role: String?
    @Nullable public var label: String?
    public var secure: Bool

    public init(role: String?, label: String?, secure: Bool) {
        self.role = role
        self.label = label
        self.secure = secure
    }
}

public struct ScreenContext: Codable, Sendable, Equatable {
    @Nullable public var app: String?
    @Nullable public var bundleId: String?
    @Nullable public var pid: Int?
    @Nullable public var windowTitle: String?
    @Nullable public var url: String?
    @Nullable public var focused: ScreenFocused?
    public var controls: [ScreenControl]

    public init(
        app: String?, bundleId: String?, pid: Int?, windowTitle: String?, url: String?,
        focused: ScreenFocused?, controls: [ScreenControl]
    ) {
        self.app = app
        self.bundleId = bundleId
        self.pid = pid
        self.windowTitle = windowTitle
        self.url = url
        self.focused = focused
        self.controls = controls
    }
}

public enum ScreenStatus: String, Codable, Sendable {
    case ok, refused
}

public struct ScreenResultBody: Codable, Sendable, Equatable {
    public var replyTo: String
    public var status: ScreenStatus
    @Nullable public var reason: ScreenRefusal?
    @Nullable public var shotId: String?
    public var width: Int
    public var height: Int
    @Nullable public var image: ScreenImage?
    @Nullable public var cursor: ShotPoint?
    @Nullable public var context: ScreenContext?
    @Nullable public var display: ScreenDisplay?

    public init(
        replyTo: String, status: ScreenStatus, reason: ScreenRefusal?, shotId: String?, width: Int,
        height: Int, image: ScreenImage?, cursor: ShotPoint?, context: ScreenContext?,
        display: ScreenDisplay? = nil
    ) {
        self.replyTo = replyTo
        self.status = status
        self.reason = reason
        self.shotId = shotId
        self.width = width
        self.height = height
        self.image = image
        self.cursor = cursor
        self.context = context
        self.display = display
    }

    public static func refused(replyTo: String, _ reason: ScreenRefusal) -> ScreenResultBody {
        ScreenResultBody(
            replyTo: replyTo, status: .refused, reason: reason, shotId: nil, width: 0, height: 0, image: nil,
            cursor: nil, context: nil)
    }
}

/// brain → client: what is at a point of a shot, or the focused element (`point: nil`).
public struct HitTestBody: Codable, Sendable, Equatable {
    public var shotId: String
    @Nullable public var point: ShotPoint?

    public init(shotId: String, point: ShotPoint?) {
        self.shotId = shotId
        self.point = point
    }
}

public struct HitFacts: Codable, Sendable, Equatable {
    @Nullable public var role: String?
    @Nullable public var subrole: String?
    @Nullable public var label: String?
    /// The nearest named ancestor's label (the AX path's `near`), for the send and spend checks.
    @Nullable public var near: String?
    /// The element's value (≤ 80), never for a secure element.
    @Nullable public var value: String?
    public var secure: Bool
    @Nullable public var inWeb: Bool?
    /// v1.16 (ADR 0072's Return structure, from the same ancestor walk as `inWeb`; nil is unknown).
    @Nullable public var container: HitContainer?
    @Nullable public var inSearch: Bool?
    @Nullable public var inToolbar: Bool?
    @Nullable public var autocomplete: Bool?
    /// The element's window has a default button (Return fires it first).
    @Nullable public var defaultButton: Bool?
    @Nullable public var bundleId: String?
    @Nullable public var pid: Int?
    @Nullable public var fingerprint: String?
    /// v1.19 (v0.2): the host of the web page holding the element (lowercase, ≤ 253), read at hit time from
    /// its AXWebArea's AXURL; nil outside web content. The gate's assistant-site rule reads it.
    @Nullable public var site: String?

    public init(
        role: String?, subrole: String?, label: String?, near: String? = nil, value: String? = nil,
        secure: Bool,
        inWeb: Bool?, container: HitContainer? = nil, inSearch: Bool? = nil, inToolbar: Bool? = nil,
        autocomplete: Bool? = nil, defaultButton: Bool? = nil, bundleId: String?, pid: Int?,
        fingerprint: String?, site: String? = nil
    ) {
        self.site = site
        self.role = role
        self.subrole = subrole
        self.label = label
        self.near = near
        self.value = secure ? nil : value
        self.secure = secure
        self.inWeb = inWeb
        self.container = container
        self.inSearch = inSearch
        self.inToolbar = inToolbar
        self.autocomplete = autocomplete
        self.defaultButton = defaultButton
        self.bundleId = bundleId
        self.pid = pid
        self.fingerprint = fingerprint
    }
}

/// The element's nearest modal container (F137's rule, v1.16).
public enum HitContainer: String, Codable, Sendable {
    case none, sheet, dialog, popover
}

public enum HitStatus: String, Codable, Sendable {
    case ok, none, refused
}

public enum HitRefusal: String, Codable, Sendable {
    case stale
    case outOfRange = "out_of_range"
    case privateMode = "private_mode"
    case deniedApp = "denied_app"
    case stopped
    case privateWindow = "private_window"
    // v1.18 file-tools (ADR 0079)
    case offLimits = "off_limits"
    case notFound = "not_found"
    case exists
}

public struct HitResultBody: Codable, Sendable, Equatable {
    public var replyTo: String
    public var status: HitStatus
    @Nullable public var reason: HitRefusal?
    @Nullable public var facts: HitFacts?
    @Nullable public var screen: Point?

    public init(replyTo: String, status: HitStatus, reason: HitRefusal?, facts: HitFacts?, screen: Point?) {
        self.replyTo = replyTo
        self.status = status
        self.reason = reason
        self.facts = facts
        self.screen = screen
    }
}

public enum CuMember: String, Codable, Sendable, CaseIterable {
    case leftClick = "left_click"
    case rightClick = "right_click"
    case middleClick = "middle_click"
    case doubleClick = "double_click"
    case tripleClick = "triple_click"
    case mouseMove = "mouse_move"
    case leftClickDrag = "left_click_drag"
    case leftMouseDown = "left_mouse_down"
    case leftMouseUp = "left_mouse_up"
    case scroll, type, key
    case holdKey = "hold_key"
    case launch
    // v1.16 direct routes (ADR 0076)
    case paste
    case openURL = "open_url"
    case spotlight
    case spaceLeft = "space_left"
    case spaceRight = "space_right"
    // v1.17 system controls (ADR 0078)
    case media, window
    // v1.18 file-tools (ADR 0079)
    case files
    // v1.22 integrations (ADR 0085)
    case integration
    /// v1.25 (live map): act on one map element by id (`args.map`).
    case mapAct = "map_act"
}

public struct InputArgs: Codable, Sendable, Equatable {
    @Nullable public var point: ShotPoint?
    @Nullable public var to: ShotPoint?
    @Nullable public var text: String?
    @Nullable public var direction: ScrollDirection?
    @Nullable public var amount: Int?
    @Nullable public var `repeat`: Int?
    @Nullable public var durationMs: Int?
    @Nullable public var mods: String?
    /// v1.18 (ADR 0079): member `files` only.
    @Nullable public var files: FileArgs?
    /// v1.22 (ADR 0085): member `integration` only.
    @Nullable public var integration: IntegrationArgs?
    /// v1.25 (live map): member `map_act` only.
    @Nullable public var map: MapActArgs?

    public init(
        point: ShotPoint? = nil, to: ShotPoint? = nil, text: String? = nil, direction: ScrollDirection? = nil,
        amount: Int? = nil, repeat: Int? = nil, durationMs: Int? = nil, mods: String? = nil,
        files: FileArgs? = nil, integration: IntegrationArgs? = nil, map: MapActArgs? = nil
    ) {
        self.map = map
        self.point = point
        self.to = to
        self.text = text
        self.direction = direction
        self.amount = amount
        self.repeat = `repeat`
        self.durationMs = durationMs
        self.mods = mods
        self.files = files
        self.integration = integration
    }
}

/// brain → client: one gated computer-use action. Carries the gate ticket (MAC over the body without it).
public struct InputBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var decisionId: String
    public var ticket: String
    public var armId: String
    public var expiresNs: Int64
    public var taskSeq: Int64
    public var shotId: String
    public var member: CuMember
    public var args: InputArgs
    public var app: AppTarget
    @Nullable public var fingerprint: String?
}

public enum InputStatus: String, Codable, Sendable {
    case done, failed, refused
}

public enum InputReason: String, Codable, Sendable, Error {
    case stopped
    case notArmed = "not_armed"
    case badTicket = "bad_ticket"
    case expired, replayed, replaced, busy
    case privateMode = "private_mode"
    case wrongApp = "wrong_app"
    case stale
    case outOfRange = "out_of_range"
    case secureField = "secure_field"
    case userActive = "user_active"
    case unsupported, failed, gone
    case privateWindow = "private_window"
    /// v1.17 (ADR 0078): the app a `window` step arranges isn't running.
    case notRunning = "not_running"
    // v1.18 file-tools (ADR 0079)
    case offLimits = "off_limits"
    case notFound = "not_found"
    case exists
    /// v1.22 (ADR 0085): macOS access to the calendar, reminders or contacts isn't granted.
    case noAccess = "no_access"
    /// v1.25 (live map): another control answers at the click point; the target is disabled.
    case covered, disabled
}

public struct InputResultBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var status: InputStatus
    @Nullable public var reason: InputReason?
    /// v1.24: the `stale` refusal's sub-cause; nil for anything else or when unknown.
    @Nullable public var staleWhy: StaleWhy?
    @Nullable public var ms: Int?
    /// v1.18 (ADR 0079): a `files` step's answer.
    @Nullable public var files: FileOutcome?
    /// v1.20 (ADR 0082): whether the front window's AX snapshot changed after a done pointer or key step;
    /// nil is unknown (not measured, unreadable, or not done).
    @Nullable public var changed: Bool?
    /// v1.22 (ADR 0085): an `integration` step's answer.
    @Nullable public var integration: IntegrationOutcome?
    /// v1.25 (live map): a `map_act` step's judged effect.
    @Nullable public var map: MapOutcome?

    public init(
        actionId: String, status: InputStatus, reason: InputReason?, ms: Int?, files: FileOutcome? = nil,
        changed: Bool? = nil, integration: IntegrationOutcome? = nil, staleWhy: StaleWhy? = nil,
        map: MapOutcome? = nil
    ) {
        self.map = map
        self.actionId = actionId
        self.status = status
        self.reason = status == .done ? nil : reason
        self.staleWhy = status != .done && reason == .stale ? staleWhy : nil
        self.ms = ms
        self.files = files
        self.changed = changed
        self.integration = integration
    }
}
