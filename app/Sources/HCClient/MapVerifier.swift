import Foundation
import HCAccess
import HCProtocol

/// Live map verifier (docs/engine/plan.md § 10.6): the facts saved right before an action, and the judgement
/// of what changed after it. Never trusts a return code.
public struct MapFacts: Equatable, Sendable {
    public var url: String?
    public var title: String?
    public var windows: Int
    public var focused: AXNode?
    public var frame: AXRect?
    public var enabled: Bool?
    public var selected: Bool?
    public var expanded: Bool?
    public var label: String?
    /// Whether the target's value contains the expected text (`text` effects only; the value stays local).
    public var hasText: Bool
    public var fingerprint: UInt64?
    public var count: Int?
    public var loading: Bool
    /// v1.28: an in-process digest of the target's value (`text` effects only; the value stays local) and
    /// whether it is exactly the expected text: retyping over a field that already contained the text counts
    /// once the value changed or reads exactly the text.
    public var valueDigest: Int? = nil
    public var textExact: Bool = false
    /// The web area found now (from the window, not the one the map was built on: Chrome leaves the old one
    /// answering with its old address and controls after a navigation replaced it).
    public var area: AXNode? = nil
    /// A navigation is pending: the page says it is loading, or the map's web area is gone and no new one (or
    /// one without an address yet) took its place.
    public var pending: Bool = false
    /// 2026-12-26 (forms): an in-process digest of the visible static texts near the target (`any` clicks
    /// only; texts stay local). A calendar's month arrow redraws only texts, which pass A doesn't see.
    public var textsDigest: Int? = nil
    /// v1.29 native: the facts come from the window's native walk (no page, nothing pending); a walk cut by
    /// time has no fingerprint, and a missing one never counts as a change.
    public var native: Bool = false
    /// v1.29 native: the rows the window's tables and outlines hold (`AXRows` counts, not only the visible).
    public var rows: Int? = nil
    /// v1.29 native: an in-process digest of the target's setting (a pop-up's item, a slider's value).
    public var setting: Int? = nil
    /// v1.29 native: the target's own menu is showing (a pop-up or menu button, a menu bar item).
    public var menuOpen: Bool = false
    /// 2026-12-26 (editing): the target is a text field, text area or editor: the focus landing on it, or its
    /// caret / selection moving (`caret`: "location,length/characters", never its text), is the click's
    /// effect (it is where the next keys go), not the side effect every click has.
    public var editable: Bool = false
    public var caret: String? = nil
}

public struct MapVerifier: Sendable {
    public static let noEffectMs = 800
    public static let pageMs = 10_000
    public static let otherMs = 1_500
    public static let pollMs = 100
    /// A page whose only change is the focus waits this long without any other change.
    public static let focusQuietMs = 3_000

    let ax: any MapAX
    let reader: MapReader

    /// The facts now, for `target` in `snap`. `text`: the text a `type` expects to see in the field.
    func facts(_ snap: MapSnapshot, _ target: MapElement, text: String?, texts: Bool = false) -> MapFacts {
        if snap.native { return nativeFacts(snap, target, text: text) }
        let app = ax.application(pid: snap.pid)
        let windows = (ax.children(app, max: 32) ?? []).filter { ax.read($0).role == "AXWindow" }.count
        // the window's web area now (bounded walk, ~40 reads in Chrome): a navigation replaces it
        let page = snap.area == nil ? nil : reader.find(app)
        let area = page?.area
        let areaRead = page?.areaRead
        let title = page?.title ?? ax.focusedWindow(app).flatMap { ax.read($0).title }
        let t = ax.read(target.node)
        var hasText = false
        var digest: Int?
        var exact = false
        if let text, t.status == .ok, !t.secure, let v = ax.value(target.node, max: 4000) {
            hasText = v.localizedCaseInsensitiveContains(text)
            digest = v.hashValue
            exact = MapForms.same(v, text)
        }
        var selected = t.selected
        if t.status == .ok, let role = t.role, MapRoles.stateValued.contains(role),
            let v = ax.value(target.node, max: 4)
        {
            selected = v == "1" || v == "true"  // a checkbox's or switch's value is its state
        }
        let url = areaRead?.status == .ok ? areaRead?.url : nil
        let loading =
            area.map { a in ax.loadingProgress(a).map { $0 < 1 } ?? false || ax.busy(a) } ?? false
            || Self.loadingTitle(title)
        let pending = loading || (snap.area != nil && (area == nil || url == nil))
        var fp: UInt64?
        var count: Int?
        if let area, let nodes = reader.controls(area, visible: snap.visible),
            let read = reader.elements(nodes)
        {
            fp = MapFingerprint.of(read)
            count = read.count
        }
        var facts = MapFacts(
            url: url, title: title, windows: windows,
            focused: ax.focused(app), frame: t.status == .ok ? t.frame : nil, enabled: t.enabled,
            selected: selected, expanded: t.expanded, label: t.title ?? t.description, hasText: hasText,
            fingerprint: fp, count: count, loading: loading, valueDigest: digest, textExact: exact,
            area: area,
            pending: pending, textsDigest: texts ? nearTexts(area, around: t.frame ?? target.frame) : nil)
        caret(&facts, target.node, t)
        return facts
    }

    /// `editable` and `caret` for a non-secure text target (`MapFacts.editable`).
    func caret(_ facts: inout MapFacts, _ node: AXNode, _ t: MapRead) {
        guard t.status == .ok, !t.secure, let role = t.role, MapRoles.text.contains(role) else { return }
        facts.editable = true
        if let range = ax.attribute(node, "AXSelectedTextRange", max: 40) {
            facts.caret = range + "/" + (ax.attribute(node, "AXNumberOfCharacters", max: 12) ?? "")
        }
    }

    static let nearTextPt = 300.0

    /// The visible static texts within 300 pt of `box`, as one digest (their values and rounded frames).
    func nearTexts(_ area: AXNode?, around box: AXRect) -> Int? {
        guard let area,
            let found = ax.search(area, keys: [.staticText], text: nil, visibleOnly: true, limit: 200)
        else { return nil }
        var hasher = Hasher()
        for node in found {
            let r = ax.read(node)
            guard r.status == .ok, !r.secure, r.role == "AXStaticText", let f = r.frame,
                abs(f.center.x - box.center.x) <= Self.nearTextPt,
                abs(f.center.y - box.center.y) <= Self.nearTextPt
            else { continue }
            hasher.combine(ax.value(node, max: 120))
            hasher.combine(MapFingerprint.rounded(f))
        }
        return hasher.finalize()
    }

    /// Safari and some apps title a window "Loading…" until the page commits.
    static func loadingTitle(_ title: String?) -> Bool {
        guard let title else { return false }
        return title.hasPrefix("Loading") || title.hasPrefix("Untitled - Loading")
    }

    /// What changed between two fact sets, strongest first. The focus moving onto the clicked element itself is
    /// what any click does in a browser: it doesn't count (else a dead button would never be `noEffect`).
    static func changes(_ a: MapFacts, _ b: MapFacts, target: AXNode? = nil) -> [MapEffect] {
        var out: [MapEffect] = []
        // while no new page is there yet (no web area, or one without an address) nothing about the page counts
        let gap = b.pending && (b.area == nil || b.url == nil)
        if !gap, a.url != b.url { out.append(.address) }
        // a new web area with the same address that finished loading (a reload, a form posted to itself)
        if !gap, a.url == b.url, a.area != nil, b.area != a.area, !b.loading { out.append(.address) }
        if a.title != b.title, !loadingTitle(b.title) { out.append(.title) }  // "Loading…" is not the page
        if b.windows > a.windows { out.append(.window) }
        if let ca = a.count, let cb = b.count, cb > ca { out.append(.dialog) }
        if a.selected != b.selected || a.expanded != b.expanded || a.enabled != b.enabled
            || a.label != b.label
        {
            out.append(.control)
        }
        if b.hasText, !a.hasText || a.valueDigest != b.valueDigest || b.textExact { out.append(.text) }
        if a.focused != b.focused, b.focused == nil || b.focused != target || b.editable {
            out.append(.focus)
        }
        if b.editable, b.caret != nil, a.caret != b.caret { out.append(.focus) }
        if b.native {
            if a.setting != b.setting || a.menuOpen != b.menuOpen { out.append(.control) }
            let fp =
                a.fingerprint != nil && b.fingerprint != nil
                && (a.fingerprint != b.fingerprint || a.textsDigest != b.textsDigest)
            if fp || (a.rows != nil && b.rows != nil && a.rows != b.rows) || a.frame != b.frame {
                out.append(.layout)
            }
            return out
        }
        if !gap, a.fingerprint != b.fingerprint || a.frame != b.frame || a.textsDigest != b.textsDigest {
            out.append(.layout)
        }
        return out
    }

    /// The effects that confirm each expectation (§ 10.6's table).
    static func confirms(_ expected: MapExpected, _ seen: [MapEffect]) -> MapEffect? {
        let wanted: [MapEffect] =
            switch expected {
            case .page: [.address, .title, .window]
            case .menu: [.window, .dialog, .control]
            case .control: [.control]
            case .text: [.text]
            case .search: [.address, .title, .layout]
            case .scroll: [.layout]
            case .any: [.address, .title, .window, .dialog, .control, .text, .focus, .layout]
            }
        return seen.first { wanted.contains($0) }
    }

    /// Polls after the action: `confirmed` on the expected effect; `noEffect` when nothing at all changed for
    /// 800 ms and no navigation is pending; otherwise `uncertain` at the deadline. A page (§ 10.6) waits up to
    /// 10 s while a navigation is pending (the page loading, its web area gone or replaced) and stops earlier
    /// only once nothing is pending and nothing moved for 1.5 s (3 s when only the focus moved: a focus change
    /// is never the page, and a slow server shows nothing else before the new page commits). Else 1.5 s.
    /// `halted`: a stop or the user's input ends the wait (uncertain). The brain shows the waiting state.
    func judge(
        _ expected: MapExpected, before: MapFacts, target: AXNode?, now: () -> MapFacts,
        sleepMs: (Int) -> Void,
        halted: () -> Bool
    ) -> (MapActOutcome, MapEffect, Int) {
        var waited = 0
        var lastFP = before.fingerprint
        var steady = 0
        var everPending = false
        while true {
            sleepMs(Self.pollMs)
            waited += Self.pollMs
            let after = now()
            let seen = Self.changes(before, after, target: target)
            if let effect = Self.confirms(expected, seen) { return (.confirmed, effect, waited) }
            if halted() { return (.uncertain, seen.first ?? .none, waited) }
            // a load that was already running before the action is not this action's navigation
            let pending = after.pending && !(before.loading && after.area == before.area)
            everPending = everPending || pending
            if seen.isEmpty, !everPending, waited >= Self.noEffectMs { return (.noEffect, .none, waited) }
            steady = after.fingerprint == lastFP && !pending ? steady + Self.pollMs : 0
            lastFP = after.fingerprint
            let page = expected == .page
            let deadline = page ? Self.pageMs : Self.otherMs
            let quiet = seen.allSatisfy { $0 == .focus } ? Self.focusQuietMs : Self.otherMs
            // a page that stopped loading and changing for a while won't navigate any more
            let settled = page && !pending && steady >= quiet
            if waited >= deadline || settled {
                if halted() { return (.uncertain, seen.first ?? .none, waited) }  // a stop is never noEffect
                return (seen.isEmpty && !everPending ? .noEffect : .uncertain, seen.first ?? .none, waited)
            }
        }
    }
}
