// Observation bodies and shared geometry/app types (defs.schema.json): observe, observation.

public struct AppTarget: Codable, Sendable, Equatable {
    public var bundleId: String
    @Nullable public var pid: Int?

    public init(bundleId: String, pid: Int?) {
        self.bundleId = bundleId
        self.pid = pid
    }
}

public struct AppRef: Codable, Sendable, Equatable {
    public var bundleId: String
    @Nullable public var pid: Int?
    public var name: String

    public init(bundleId: String, pid: Int?, name: String) {
        self.bundleId = bundleId
        self.pid = pid
        self.name = name
    }
}

public struct Point: Codable, Sendable, Equatable {
    public var x: Int
    public var y: Int

    public init(x: Int, y: Int) {
        self.x = x
        self.y = y
    }
}

public struct Rect: Codable, Sendable, Equatable {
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
}

public struct ObserveBody: Codable, Sendable, Equatable {
    public var app: AppTarget
    public var budgetMs: Int
    @Nullable public var privateApp: String?
    @Nullable public var find: String?
    /// F051 (protocol v1.4): a step observe. The client answers as usual but keeps its act records of the
    /// turn's observation (frontmost app, window bounds, verified launch) as they are.
    public var step: Bool
}

public enum ElementFlag: String, Codable, Sendable {
    case enabled, focused, editable, selected, expanded, offscreen
}

/// F137 (ADR 0025): an element's nearest modal container. `none` only under a verified standard window.
public enum ElementContainer: String, Codable, Sendable {
    case none, sheet, dialog, popover
}

public struct Element: Codable, Sendable, Equatable {
    public var ref: String
    public var role: String
    @Nullable public var label: String?
    /// Always null when `secure` (schema rule).
    @Nullable public var value: String?
    @Nullable public var near: String?
    public var frame: Rect
    public var flags: [ElementFlag]
    public var fingerprint: String
    public var secure: Bool
    public var container: ElementContainer
    /// F186 (v1.9): the raw AX subrole when it is a valid role string, else null. Not a fingerprint input.
    @Nullable public var subrole: String?
    /// F186 (v1.9): under an `AXWebArea`; null when the walk couldn't verify an ancestor's role.
    @Nullable public var inWeb: Bool?
    /// F186 Rev 3 (v1.9): the root window has a default button; null when the walk couldn't tell.
    @Nullable public var windowDefaultButton: Bool?
    /// return-smart (v1.14, ADR 0072): under a search landmark, under a toolbar, a suggestion-list text
    /// field; null when the walk couldn't tell. Not fingerprint inputs.
    @Nullable public var inSearch: Bool?
    @Nullable public var inToolbar: Bool?
    @Nullable public var autocomplete: Bool?

    public init(
        ref: String, role: String, label: String?, value: String?, near: String?, frame: Rect,
        flags: [ElementFlag], fingerprint: String, secure: Bool, container: ElementContainer,
        subrole: String? = nil, inWeb: Bool? = nil, windowDefaultButton: Bool? = nil,
        inSearch: Bool? = nil, inToolbar: Bool? = nil, autocomplete: Bool? = nil
    ) {
        self.inSearch = inSearch
        self.inToolbar = inToolbar
        self.autocomplete = autocomplete
        self.subrole = subrole
        self.inWeb = inWeb
        self.windowDefaultButton = windowDefaultButton
        self.ref = ref
        self.role = role
        self.label = label
        self.value = value
        self.near = near
        self.frame = frame
        self.flags = flags
        self.fingerprint = fingerprint
        self.secure = secure
        self.container = container
    }
}

public struct WindowInfo: Codable, Sendable, Equatable {
    @Nullable public var title: String?
    public var frame: Rect

    public init(title: String?, frame: Rect) {
        self.title = title
        self.frame = frame
    }
}

public enum Reach: String, Codable, Sendable {
    case ok, minimized, fullscreen
    case offSpace = "off_space"
    case offStage = "off_stage"
    case notRunning = "not_running"
}

public enum ObservationCapability: String, Codable, Sendable {
    case axRich = "ax_rich"
    case axPartial = "ax_partial"
    case opaque
}

public struct ObservationBody: Codable, Sendable, Equatable {
    public var gen: Int64
    public var app: AppRef
    @Nullable public var window: WindowInfo?
    public var reach: Reach
    public var capability: ObservationCapability
    public var elements: [Element]
    public var truncated: Bool
    public var walkUs: Int64
    /// F179 (v1.2): the target app's own UI language as the client resolved it; null when unknown (the
    /// brain then treats the UI as non-English, fail closed).
    @Nullable public var appLanguage: String?

    public init(
        gen: Int64, app: AppRef, window: WindowInfo?, reach: Reach, capability: ObservationCapability,
        elements: [Element], truncated: Bool, walkUs: Int64, appLanguage: String? = nil
    ) {
        self.gen = gen
        self.app = app
        self.window = window
        self.reach = reach
        self.capability = capability
        self.elements = elements
        self.truncated = truncated
        self.walkUs = walkUs
        self.appLanguage = appLanguage
    }
}
