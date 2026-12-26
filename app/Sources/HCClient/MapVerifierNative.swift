import Foundation
import HCAccess

/// v1.29 verifier for a native window (docs/engine/plan.md § 10.6): a window or sheet appears (`window`),
/// the target's value, selection, state or its own menu changes (`control`), the window's title changes
/// (`title`), new controls appear (`dialog`), and controls or the tables' row counts change (`layout`).
extension MapVerifier {
    func nativeFacts(_ snap: MapSnapshot, _ target: MapElement, text: String?) -> MapFacts {
        let app = ax.application(pid: snap.pid)
        let window = ax.focusedWindow(app)
        let windowRead = window.map { ax.read($0) }
        // windows and sheets (a sheet is a child of its window, and may be the focused window itself)
        var shown = Set<AXNode>()
        for top in (ax.children(app, max: 32) ?? []) + (window.map { [$0] } ?? []) {
            let role = ax.read(top).role
            if role == "AXSheet" { shown.insert(top) }
            guard role == "AXWindow" else { continue }
            shown.insert(top)
            for kid in ax.children(top, max: 64) ?? [] where ax.read(kid).role == "AXSheet" {
                shown.insert(kid)
            }
        }
        let windows = shown.count
        let t = ax.read(target.node)
        var facts = MapFacts(
            url: nil, title: windowRead?.title, windows: windows, focused: ax.focused(app),
            frame: t.status == .ok ? t.frame : nil, enabled: t.enabled, selected: t.selected,
            expanded: t.expanded, label: t.title ?? t.description, hasText: false, fingerprint: nil,
            count: nil,
            loading: false, area: snap.area)
        facts.native = true
        // opening its menu (to validate it) changes the command's own state: never the effect
        if target.menu {
            (facts.frame, facts.enabled, facts.selected, facts.expanded, facts.label) = (
                nil, nil, nil, nil, nil
            )
            return windowFacts(facts, snap, window: window, windowRead: windowRead)
        }
        caret(&facts, target.node, t)
        if t.status == .ok, !t.secure, let role = t.role {
            if let text, MapRoles.text.contains(role), let v = ax.value(target.node, max: 4000) {
                facts.hasText = v.localizedCaseInsensitiveContains(text)
                facts.valueDigest = v.hashValue
                facts.textExact = MapForms.same(v, text)
            }
            if MapRoles.stateValued.contains(role), let v = ax.value(target.node, max: 4) {
                facts.selected = v == "1" || v == "true"
            }
            if MapRoles.settingValued.contains(role) {
                facts.setting = ax.value(target.node, max: 200)?.hashValue
            }
            facts.menuOpen = (ax.children(target.node, max: 4) ?? []).contains { kid in
                let k = ax.read(kid)
                return k.role == "AXMenu" && k.frame?.isUsable == true
            }
        }
        return windowFacts(facts, snap, window: window, windowRead: windowRead)
    }

    /// The window's part of the facts: its controls, texts and table rows now.
    func windowFacts(_ facts: MapFacts, _ snap: MapSnapshot, window: AXNode?, windowRead: MapRead?)
        -> MapFacts
    {
        var facts = facts
        // the window now (a sheet or a new window may have taken the focus: its controls are the change)
        guard let root = window ?? snap.area else { return facts }
        // one read per element for this poll
        let reader = MapReader(ax: MapReadCache(ax), sleepMs: reader.sleepMs, nowMs: reader.nowMs)
        let walk = reader.nativeWalk(
            root, frame: windowRead?.frame ?? snap.visible, texts: true,
            deadlineMs: MapReader.verifyDeadlineMs)
        if !walk.late, let read = reader.elements(Array(walk.controls.prefix(MapReader.limit))) {
            facts.count = read.count
            facts.fingerprint = MapFingerprint.of(read)
            // a status line or a counter that the action rewrote (texts stay local: a digest only)
            var hasher = Hasher()
            for (_, text) in walk.texts {
                hasher.combine(text.label)
                hasher.combine(MapFingerprint.rounded(text.frame))
            }
            facts.textsDigest = hasher.finalize()
        }
        if !walk.tables.isEmpty {
            facts.rows = walk.tables.reduce(0) { $0 + (ax.count($1, "AXRows") ?? 0) }
        }
        return facts
    }
}
