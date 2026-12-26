import Foundation

// v1.25 live map (docs/engine/plan.md § 3, § 10). Labels and titles are untrusted page text; no element ever
// carries a value (sensitive or not).

/// brain → client: the front app's current map. `text`: pass B (a named search); `boxes`: pass C.
public struct MapBody: Codable, Sendable, Equatable {
    @Nullable public var text: String?
    public var boxes: Bool
    /// v1.26: also the ancestry (`groups`) and the visible texts (`texts`) for Lists (plan § 10.3).
    public var lists: Bool
    /// v1.27: pass B also finds named controls outside the visible part (the brain scrolls to them first).
    public var beyond: Bool
    /// v1.29: also the app's menu bar commands (`menu` elements, with their keyboard shortcuts).
    public var menus: Bool
    /// v1.30: pass B also keeps named elements that list no AXPress (a hover menu's trigger, a drag's ends),
    /// with `press` false.
    public var plain: Bool
    /// v1.30: a second named search (a drag's drop target), with the same passes as `text`.
    @Nullable public var also: String?

    public init(
        text: String? = nil, boxes: Bool = false, lists: Bool = false, beyond: Bool = false,
        menus: Bool = false, plain: Bool = false, also: String? = nil
    ) {
        self.text = text
        self.boxes = boxes
        self.lists = lists
        self.beyond = beyond
        self.menus = menus
        self.plain = plain
        self.also = also
    }
}

public enum MapStatus: String, Codable, Sendable {
    case ok
    case notReady = "not_ready"
    case noWebContent = "no_web_content"
    case refused
}

public enum MapRefusal: String, Codable, Sendable {
    case privateMode = "private_mode"
    case deniedApp = "denied_app"
    case stopped
    case privateWindow = "private_window"
    case failed
    case noPermission = "no_permission"
}

/// One element of the map: `x`, `y`, `w`, `h` in global points (top-left origin of the main display).
public struct MapElementBody: Codable, Sendable, Equatable {
    public var id: Int
    public var role: String
    /// v1.31: the raw AX subrole when it is a valid role string (AXToggle: a toggle button), else nil.
    @Nullable public var subrole: String?
    @Nullable public var label: String?
    /// The nearest named ancestor's label (≤ 120, no control characters).
    @Nullable public var near: String?
    public var inferred: Bool
    public var x: Int
    public var y: Int
    public var w: Int
    public var h: Int
    public var enabled: Bool
    public var focused: Bool
    @Nullable public var selected: Bool?
    public var press: Bool
    public var sensitive: Bool
    public var window: Int
    /// v1.26: the nearest ancestor in `groups` (nil without `lists`).
    @Nullable public var group: Int?
    /// v1.29: a menu command's keyboard shortcut in the key grammar ("cmd+shift+n"), else nil.
    @Nullable public var keys: String?
    /// v1.29: an item of the app's menu bar (pressed through accessibility, never clicked; its frame may be
    /// empty while its menu is closed).
    public var menu: Bool
    /// v1.30: inside an embedded frame's web area (cross-origin frames too); its text is page text all the same.
    public var inFrame: Bool

    public init(
        id: Int, role: String, label: String?, near: String? = nil, inferred: Bool, x: Int, y: Int, w: Int,
        h: Int, enabled: Bool,
        focused: Bool, selected: Bool?, press: Bool, sensitive: Bool, window: Int, group: Int? = nil,
        keys: String? = nil, menu: Bool = false, inFrame: Bool = false, subrole: String? = nil
    ) {
        self.subrole = subrole
        self.keys = keys
        self.menu = menu
        self.id = id
        self.role = role
        self.label = label
        self.near = near
        self.inferred = inferred
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.enabled = enabled
        self.focused = focused
        self.selected = selected
        self.press = press
        self.sensitive = sensitive
        self.window = window
        self.group = group
        self.inFrame = inFrame
    }
}

/// v1.26: one ancestor of map elements or texts (up to 8 levels): role, subrole and frame, never a label.
public struct MapGroupBody: Codable, Sendable, Equatable {
    public var id: Int
    @Nullable public var parent: Int?
    public var role: String
    @Nullable public var subrole: String?
    public var x: Int
    public var y: Int
    public var w: Int
    public var h: Int

    public init(id: Int, parent: Int?, role: String, subrole: String?, x: Int, y: Int, w: Int, h: Int) {
        self.id = id
        self.parent = parent
        self.role = role
        self.subrole = subrole
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }
}

/// v1.26: one visible static text (untrusted page text) and its nearest ancestor in `groups`.
public struct MapTextBody: Codable, Sendable, Equatable {
    @Nullable public var group: Int?
    public var label: String
    public var x: Int
    public var y: Int
    public var w: Int
    public var h: Int

    public init(group: Int?, label: String, x: Int, y: Int, w: Int, h: Int) {
        self.group = group
        self.label = label
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }
}

/// v1.27: the visible part of the web area (its frame clipped to the window), in global points.
public struct MapViewBody: Codable, Sendable, Equatable {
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

public struct MapResultBody: Codable, Sendable, Equatable {
    public var replyTo: String
    public var status: MapStatus
    @Nullable public var reason: MapRefusal?
    @Nullable public var mapVersion: Int?
    @Nullable public var fingerprint: String?
    @Nullable public var app: AppTarget?
    @Nullable public var site: String?
    @Nullable public var title: String?
    public var stale: Bool
    public var truncated: Bool
    public var ms: Int
    public var elements: [MapElementBody]
    public var groups: [MapGroupBody]
    public var texts: [MapTextBody]
    /// v1.27: what is visible (elements outside it, found by a `beyond` search, need a scroll first).
    @Nullable public var view: MapViewBody?

    public init(
        replyTo: String, status: MapStatus, reason: MapRefusal? = nil, mapVersion: Int? = nil,
        fingerprint: String? = nil, app: AppTarget? = nil, site: String? = nil, title: String? = nil,
        stale: Bool = false, truncated: Bool = false, ms: Int = 0, elements: [MapElementBody] = [],
        groups: [MapGroupBody] = [], texts: [MapTextBody] = [], view: MapViewBody? = nil
    ) {
        self.replyTo = replyTo
        self.status = status
        self.reason = status == .refused ? reason ?? .failed : nil
        self.mapVersion = mapVersion
        self.fingerprint = fingerprint
        self.app = app
        self.site = site
        self.title = title
        self.stale = stale
        self.truncated = truncated
        self.ms = ms
        self.elements = elements
        self.groups = groups
        self.texts = texts
        self.view = view
    }
}

public enum MapActKind: String, Codable, Sendable {
    case click, focus, type, key, choose, set
    /// v1.30: `slide` sets a slider to `text` ("30%", "200", "min", "max"); `hover` rests the pointer on the
    /// element (a hover menu opens); `drag` presses it, moves in steps and releases on `drop`.
    case slide, hover, drag
    /// v1.32: `append` types `text` after what a field, text area or editor holds (caret to the end, nothing
    /// selected or replaced; one leading "\n" starts a new line in a text area), then reads it back at the end.
    case append
}

/// What the action is expected to do (§ 10.6's table, closed).
public enum MapExpected: String, Codable, Sendable {
    case page, menu, control, text, search, scroll, any
}

public struct MapJudged: Codable, Sendable, Equatable {
    public var role: String
    @Nullable public var label: String?
    /// The nearest named ancestor's label the gate read (the money and send rules), and whether the label
    /// was inferred from a child's text.
    @Nullable public var near: String?
    public var inferred: Bool
    public var sensitive: Bool

    public init(role: String, label: String?, near: String? = nil, inferred: Bool = false, sensitive: Bool) {
        self.role = role
        self.label = label
        self.near = near
        self.inferred = inferred
        self.sensitive = sensitive
    }
}

/// v1.30: a drag's drop target in the same map version, with the facts the gate judged of it.
public struct MapDrop: Codable, Sendable, Equatable {
    public var elementId: Int
    public var judged: MapJudged

    public init(elementId: Int, judged: MapJudged) {
        self.elementId = elementId
        self.judged = judged
    }
}

public struct MapActArgs: Codable, Sendable, Equatable {
    public var mapVersion: Int
    public var elementId: Int
    public var kind: MapActKind
    public var expected: MapExpected
    public var judged: MapJudged
    /// v1.30: `drag` only (a drag without one is refused).
    @Nullable public var drop: MapDrop?

    public init(
        mapVersion: Int, elementId: Int, kind: MapActKind, expected: MapExpected, judged: MapJudged,
        drop: MapDrop? = nil
    ) {
        self.mapVersion = mapVersion
        self.elementId = elementId
        self.kind = kind
        self.expected = expected
        self.judged = judged
        self.drop = drop
    }
}

public enum MapActOutcome: String, Codable, Sendable {
    case confirmed
    case noEffect = "no_effect"
    case uncertain, blocked
}

public enum MapEffect: String, Codable, Sendable {
    case address, title, window, dialog, control, text, focus, layout, none
}

public enum MapRoute: String, Codable, Sendable {
    case click
    case clickPoint2 = "click_point2"
    case keys, type
    /// v1.29: a native control pressed through accessibility (AXPress; never on web content).
    case press
    /// v1.30: a press, moves and a release (a drag, or a slider's thumb).
    case drag
}

public struct MapTimings: Codable, Sendable, Equatable {
    public var findMs: Int
    public var checkMs: Int
    public var actMs: Int
    public var verifyMs: Int

    public init(findMs: Int = 0, checkMs: Int = 0, actMs: Int = 0, verifyMs: Int = 0) {
        self.findMs = findMs
        self.checkMs = checkMs
        self.actMs = actMs
        self.verifyMs = verifyMs
    }
}

public struct MapOutcome: Codable, Sendable, Equatable {
    public var outcome: MapActOutcome
    public var effectSeen: MapEffect
    public var routeUsed: MapRoute
    public var timings: MapTimings

    public init(outcome: MapActOutcome, effectSeen: MapEffect, routeUsed: MapRoute, timings: MapTimings) {
        self.outcome = outcome
        self.effectSeen = effectSeen
        self.routeUsed = routeUsed
        self.timings = timings
    }
}

/// v1.30: the captured (main) display's size in global points (turn shots), so the brain maps map frames
/// (global points) onto shot pixels.
public struct ScreenDisplay: Codable, Sendable, Equatable {
    public var w: Int
    public var h: Int

    public init(w: Int, h: Int) {
        self.w = w
        self.h = h
    }
}
