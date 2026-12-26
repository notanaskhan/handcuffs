import Foundation
import HCAccess
import HCProtocol

/// Live map (docs/engine/plan.md § 3 "Element"): one thing on screen. `node` stays on this Mac (Observer and
/// Actor only); the wire form (`body`) never carries a value.
public struct MapElement: Equatable, Sendable {
    public var id: Int
    public var role: String
    public var subrole: String?
    public var label: String?
    public var labelIsInferred: Bool
    /// The nearest named ancestor's label (the vision path's `near`): the gate's money and send rules read it.
    public var near: String? = nil
    public var frame: AXRect
    public var enabled: Bool
    public var focused: Bool
    public var selected: Bool?
    public var expanded: Bool?
    public var canPress: Bool
    public var isSensitive: Bool
    public var window: Int
    public var node: AXNode
    /// v1.26 Lists: the nearest ancestor's id in the snapshot's `groups` (only when lists were asked for).
    public var group: Int?
    /// v1.29: a native control (outside any web area): pressed through accessibility when it lists AXPress.
    public var native: Bool = false
    /// v1.29: an item of the app's menu bar (always pressed through accessibility; empty frame while closed).
    public var menu: Bool = false
    /// v1.29: a menu command's keyboard shortcut in the key grammar ("cmd+shift+n").
    public var keys: String? = nil
    /// v1.29: inside an embedded frame's web area (MapFrames).
    public var inFrame: Bool = false

    /// The identity used to keep ids across versions: role, label and the frame rounded to 4 points.
    var key: String { "\(role)|\(label ?? "")|\(MapFingerprint.rounded(frame))" }

    var body: MapElementBody {
        func clamp(_ v: Double, _ lo: Int, _ hi: Int) -> Int {
            v.isFinite ? Swift.max(lo, Swift.min(hi, Int(v.rounded()))) : 0
        }
        let label = MapReader.clean(label)
        return MapElementBody(
            id: id, role: role, label: label, near: MapReader.clean(near), inferred: labelIsInferred,
            x: clamp(frame.x, -100_000, 100_000), y: clamp(frame.y, -100_000, 100_000),
            w: clamp(frame.width, 0, 100_000), h: clamp(frame.height, 0, 100_000), enabled: enabled,
            focused: focused, selected: selected, press: canPress, sensitive: isSensitive,
            window: Swift.min(63, Swift.max(0, window)), group: group, keys: keys, menu: menu,
            inFrame: inFrame, subrole: mapSubrole(subrole))
    }
}

/// A subrole the wire carries: "AX" and 1-60 ASCII letters, else nil (the schema's pattern).
func mapSubrole(_ subrole: String?) -> String? {
    subrole.flatMap { s in
        s.hasPrefix("AX") && s.count > 2 && s.count <= 62
            && s.dropFirst(2).allSatisfy { $0.isASCII && $0.isLetter }
            ? s : nil
    }
}

func mapClamp(_ v: Double, _ lo: Int, _ hi: Int) -> Int {
    v.isFinite ? Swift.max(lo, Swift.min(hi, Int(v.rounded()))) : 0
}

/// v1.26 Lists (plan § 10.3): one ancestor of map elements or texts, up to 8 levels, cached per build.
public struct MapGroup: Equatable, Sendable {
    public var id: Int
    public var parent: Int?
    public var role: String
    public var subrole: String?
    public var frame: AXRect

    var body: MapGroupBody {
        MapGroupBody(
            id: id, parent: parent, role: role, subrole: mapSubrole(subrole),
            x: mapClamp(frame.x, -100_000, 100_000),
            y: mapClamp(frame.y, -100_000, 100_000), w: mapClamp(frame.width, 0, 100_000),
            h: mapClamp(frame.height, 0, 100_000))
    }
}

/// v1.26 Lists: one visible static text (untrusted page text) and its nearest ancestor.
public struct MapText: Equatable, Sendable {
    public var group: Int?
    public var label: String
    public var frame: AXRect

    var body: MapTextBody {
        MapTextBody(
            group: group, label: String(label.unicodeScalars.prefix(120).map(Character.init)),
            x: mapClamp(frame.x, -100_000, 100_000), y: mapClamp(frame.y, -100_000, 100_000),
            w: mapClamp(frame.width, 0, 100_000), h: mapClamp(frame.height, 0, 100_000))
    }
}

/// The three wake outcomes (§ 10.1), never merged.
public enum MapReadiness: Equatable, Sendable {
    case ready, notReady, noWebContent
}

/// One version of an app's map.
public struct MapSnapshot: Equatable, Sendable {
    public var pid: Int32
    public var version: Int
    public var fingerprint: UInt64
    /// pass A's fingerprint alone: the no-capture refresh compares it (§ 10.2 fallback).
    public var controlsFingerprint: UInt64
    public var elements: [MapElement]
    public var readiness: MapReadiness
    public var url: String?
    public var title: String?
    /// The web area's frame clipped to its window: what can be clicked.
    public var visible: AXRect?
    public var area: AXNode?
    public var stale: Bool
    public var truncated: Bool
    public var ms: Int
    /// The passes the last request asked for (a refresh repeats them).
    public var text: String?
    public var boxes: Bool
    /// v1.26: whether this build read the ancestry and texts (a refresh repeats it).
    public var lists: Bool = false
    /// v1.27: whether pass B also searched outside the visible part (a refresh repeats it).
    public var beyond: Bool = false
    /// v1.29: whether pass B also kept named elements without AXPress, and the second named search.
    public var plain: Bool = false
    public var also: String? = nil
    /// When the store recorded this build (its clock, ms): the actor reuses a young map instead of rebuilding.
    public var builtAtMs: Int = 0
    /// Lists: parent links read so far for this web area (kept across builds; a node's parent doesn't change).
    public var parents: [AXNode: AXNode] = [:]
    public var groups: [MapGroup] = []
    public var texts: [MapText] = []
    /// v1.29: a native window's map (no page-sized web area): `area` is the window, `visible` its frame.
    public var native: Bool = false
    /// v1.29: whether this build listed the menu bar (a refresh repeats it).
    public var menus: Bool = false

    public func element(_ id: Int) -> MapElement? { elements.first { $0.id == id } }

    /// v1.29: the extra search options this build ran with (a refresh repeats them).
    public var extra: MapExtra { MapExtra(plain: plain, also: also) }
}

enum MapFingerprint {
    static func rounded(_ f: AXRect) -> String {
        func r(_ v: Double) -> Int { v.isFinite ? Int((v / 4).rounded()) : 0 }
        return "\(r(f.x)),\(r(f.y)),\(r(f.width)),\(r(f.height))"
    }

    /// FNV-1a over (role, label, rounded frame, state but not focus) of every element, in order.
    static func of(_ elements: [MapElement]) -> UInt64 {
        var hash: UInt64 = 0xcbf2_9ce4_8422_2325
        func mix(_ text: String) {
            for byte in text.utf8 {
                hash ^= UInt64(byte)
                hash = hash &* 0x100_0000_01b3
            }
            hash ^= 0x1f
            hash = hash &* 0x100_0000_01b3
        }
        for e in elements {
            mix(e.key)
            // the focus is left out: clicking anything focuses it, which is not a change of the page
            mix("\(e.enabled)\(e.selected.map { "\($0)" } ?? "-")\(e.expanded.map { "\($0)" } ?? "-")")
        }
        return hash
    }

    static func text(_ value: UInt64) -> String {
        let hex = String(value, radix: 16)
        return "mfp_" + String(repeating: "0", count: max(0, 16 - hex.count)) + hex
    }
}

/// Roles § 10.1's pass A returns that a click acts on.
enum MapRoles {
    static let pressable: Set<String> = [
        "AXButton", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXMenuItem",
        "AXTab", "AXDisclosureTriangle", "AXComboBox", "AXSwitch", "AXToggle", "AXMenuBarItem", "AXCell",
        "AXRow", "AXImage", "AXGroup", "AXStaticText",
    ]
    static let controls: Set<String> = [
        "AXButton", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXTab",
        "AXDisclosureTriangle", "AXComboBox", "AXTextField", "AXTextArea", "AXSearchField",
        "AXSecureTextField",
        "AXSlider", "AXIncrementor", "AXSwitch", "AXToggle", "AXMenuItem",
    ]
    static let text: Set<String> = [
        "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXSecureTextField",
    ]
    /// Pass C keeps these when they list AXPress.
    static let boxes: Set<String> = [
        "AXGroup", "AXImage", "AXRow", "AXCell", "AXStaticText", "AXGenericElement",
    ]
    /// A checkbox's or radio's value is its state, not user text.
    static let stateValued: Set<String> = ["AXCheckBox", "AXRadioButton", "AXSwitch", "AXToggle"]
    /// v1.29: a row or cell is named by the first text inside it (a few levels down).
    static let rowLike: Set<String> = ["AXRow", "AXCell"]
    /// v1.29: native controls whose AXPress is reliable (§ 10.5: real clicks stay for web content).
    static let nativePress: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXMenuItem",
        "AXMenuBarItem", "AXDisclosureTriangle", "AXSwitch", "AXToggle", "AXLink", "AXTab",
    ]
    /// v1.29: a native control's value is its setting (a pop-up's item, a slider's position), never typed text.
    static let settingValued: Set<String> = [
        "AXPopUpButton", "AXSlider", "AXIncrementor", "AXStepper", "AXDateField", "AXColorWell",
        "AXLevelIndicator",
    ]
}

extension AXRect {
    var area: Double { max(0, width) * max(0, height) }
    var isUsable: Bool {
        width.isFinite && height.isFinite && x.isFinite && y.isFinite && width > 0 && height > 0
    }
    var center: (x: Double, y: Double) { (x + width / 2, y + height / 2) }
    /// v1.27: an off-screen element's frame as Chromium reports it, clipped to the visible edge (finite, one
    /// side zero, the other positive).
    var isClippedEdge: Bool {
        width.isFinite && height.isFinite && x.isFinite && y.isFinite && width >= 0 && height >= 0
            && (width > 0) != (height > 0)
    }

    func intersection(_ o: AXRect) -> AXRect? {
        let x0 = max(x, o.x)
        let y0 = max(y, o.y)
        let x1 = min(x + width, o.x + o.width)
        let y1 = min(y + height, o.y + o.height)
        guard x1 > x0, y1 > y0 else { return nil }
        return AXRect(x: x0, y: y0, width: x1 - x0, height: y1 - y0)
    }

    func contains(_ px: Double, _ py: Double) -> Bool {
        isUsable && px >= x && px < x + width && py >= y && py < y + height
    }

    func close(to o: AXRect, within d: Double = 2) -> Bool {
        abs(x - o.x) <= d && abs(y - o.y) <= d && abs(width - o.width) <= d && abs(height - o.height) <= d
    }
}
