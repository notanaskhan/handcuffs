import Foundation
import HCAccess
import HCProtocol

/// One option of an open list: a web listbox / menu / suggestion item, or an item of an open native menu.
struct MapOption: Equatable {
    var node: AXNode
    var label: String
    var frame: AXRect
    var menu: Bool
    var score: Int
    /// The option's name is the value itself (folded).
    var exact: Bool = false
    /// A native menu item inside the menu's shown rows (a long menu scrolls; the rest can't be clicked).
    var reachable: Bool = true
}

/// Security review HIGH (2026-12-26): the client presses an option itself only when it is an item of an open
/// native menu named exactly the value (the gate judged that value). Any other match (a web listbox, a
/// suggestion, a starts-with or contains name) is left showing and answered `uncertain` + `dialog`: the brain
/// then presses it as its own gated `map_act` with the option's own role, label and near words (a "send now"
/// button beside a field is never pressed as an "option"). Only option-like roles count as options.
enum MapOptionRoles {
    static let web: Set<String> = ["AXStaticText", "AXMenuItem", "AXRow", "AXCell", "AXGroup", "AXListItem"]
    /// The client's answer when the brain must press the shown option (nothing was pressed after the list
    /// showed).
    static let shown = (MapActOutcome.uncertain, MapEffect.dialog)
}

/// Dropdowns and suggestions (docs/engine/plan.md § 5 R2.3, § 10.5 typing 5): open or type, wait for the list
/// (refreshed while it changes), press the option matching the value, verify the control.
extension MapActor {
    /// How long a list may take to show: a field or control that says it has one; a plain field (a list may
    /// still appear under it); a native or custom dropdown after the click.
    static let listWaitMs = 1500
    static let quietWaitMs = 600
    static let openWaitMs = 1000
    /// An option is near its control: at most this far above or below it, overlapping it sideways ± 300 pt.
    static let nearY = 450.0
    static let nearX = 300.0

    /// A field with suggestions (or none): typed one character at a time, then the matching suggestion left
    /// showing for the brain's own gated press (`uncertain` + `dialog`). No list: the typed text is the result
    /// (effect `text`).
    func suggest(
        _ value: String, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed,
        _ pid: Int32, _ timings: inout MapTimings
    ) -> Verdict {
        if let v = ax.value(el.node, max: 400), MapForms.same(v, value) { return .already }
        let before = Set(options(value, for: el, snap, pid, before: []).map(\.node))
        if let refusal = focus(el, judged, snap, passed, pid, &timings) { return .failed(refusal) }
        if let refusal = type(value, el, judged, passed, pid, oneByOne: true) { return .failed(refusal) }
        let v0 = nowMs()
        let wait = hasList(el) ? Self.listWaitMs : Self.quietWaitMs
        var found = settledOption(value, for: el, snap, pid, before: before, maxMs: wait, passed)
        if found == nil, input.held(passed) == nil, hasList(el), let word = MapForms.firstWord(value) {
            // 2026-12-26: "Dubai DXB" filters a list to nothing; its first word lists "Dubai (DXB)", which
            // holds every word said. Nothing such: the whole value is typed back (the field holds what was said).
            if let refusal = type(word, el, judged, passed, pid, oneByOne: true) { return .failed(refusal) }
            found = settledOption(
                value, for: el, snap, pid, before: before, maxMs: wait, passed, query: word)
            if found == nil, input.held(passed) == nil,
                let refusal = type(value, el, judged, passed, pid, oneByOne: true)
            {
                return .failed(refusal)
            }
        }
        guard let option = found else {
            if input.held(passed) != nil { return Verdict(outcome: .uncertain, verifyMs: nowMs() - v0) }
            let typed = MapForms.holds(ax.value(el.node, max: 400), value)
            return Verdict(
                outcome: typed ? .confirmed : .noEffect, effect: typed ? .text : .none,
                verifyMs: nowMs() - v0)
        }
        return handOver(option, el, judged, snap, passed, pid, &timings, since: v0)
    }

    /// An exact native menu item is pressed here; anything else is left showing for the brain's gated press
    /// (a native menu without an exact item is closed: the brain can't see its items).
    func handOver(
        _ option: MapOption, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed, _ pid: Int32,
        _ timings: inout MapTimings, since v0: Int
    ) -> Verdict {
        if option.menu, option.exact, option.reachable {
            return pressOption(option, control: el, snap, passed, pid, &timings, since: v0)
        }
        // scrolled out of the long menu: close it, type its name on the select
        if option.menu, option.exact {
            _ = key("escape", passed, pid)
            return typeAhead(option.label, el, judged: judged, passed, pid, since: v0)
        }
        if option.menu {
            _ = key("escape", passed, pid)
            return Verdict(outcome: .noEffect, verifyMs: nowMs() - v0)
        }
        return Verdict(
            outcome: MapOptionRoles.shown.0, effect: MapOptionRoles.shown.1, verifyMs: nowMs() - v0)
    }

    /// A native select, a custom listbox button or a menu button: opened by a click, then the option pressed.
    func dropdown(
        _ value: String, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed,
        _ pid: Int32, _ timings: inout MapTimings
    ) -> Verdict {
        if let v = ax.value(el.node, max: 400), MapForms.same(v, value) { return .already }
        let before = Set(options(value, for: el, snap, pid, before: []).map(\.node))
        if let refusal = pressOrClick(el, judged, snap, passed, pid, &timings) { return .failed(refusal) }
        let v0 = nowMs()
        guard
            let option = settledOption(
                value, for: el, snap, pid, before: before, maxMs: Self.openWaitMs, passed)
        else {
            if input.held(passed) != nil { return Verdict(outcome: .uncertain, verifyMs: nowMs() - v0) }
            _ = key("escape", passed, pid)  // close what the click opened; nothing was chosen
            return Verdict(outcome: .noEffect, verifyMs: nowMs() - v0)
        }
        return handOver(option, el, judged, snap, passed, pid, &timings, since: v0)
    }

    /// Whether the field says it has a list (a combo box, a popup or autocomplete attribute).
    func hasList(_ el: MapElement) -> Bool {
        if el.role == "AXComboBox" { return true }
        if ax.attribute(el.node, "AXHasPopup", max: 4) == "1" { return true }
        let auto = ax.attribute(el.node, "AXAutocompleteValue", max: 16)
        return auto == "list" || auto == "both"
    }

    /// Polls for the list until its best option is the same on two reads in a row (a list rebuilt while it
    /// follows the keys settles first), or nil at the deadline / on a stop.
    func settledOption(
        _ value: String, for el: MapElement, _ snap: MapSnapshot, _ pid: Int32, before: Set<AXNode>,
        maxMs: Int, _ passed: CuChecks.Passed, query: String? = nil
    ) -> MapOption? {
        var last: MapOption?
        var waited = 0
        while waited <= maxMs {
            world.sleepMs(MapVerifier.pollMs)
            waited += MapVerifier.pollMs
            if input.held(passed) != nil { return nil }
            let best = options(value, for: el, snap, pid, before: before, query: query).first
            if let best, let last, best.node == last.node, best.label == last.label { return best }
            last = best
        }
        return nil
    }

    /// The options matching `value`, best first (score, then reading order): items of an open native menu,
    /// else web elements containing the value near the control, that list AXPress, that weren't there
    /// before the action (`before`), never the control itself, its own hidden items, a field or its text.
    /// `query`: the text searched for (the value's first word when the whole value listed nothing).
    func options(
        _ value: String, for el: MapElement, _ snap: MapSnapshot, _ pid: Int32, before: Set<AXNode>,
        query: String? = nil
    ) -> [MapOption] {
        var out: [MapOption] = []
        if ["AXPopUpButton", "AXComboBox", "AXMenuButton"].contains(el.role) {
            let (menu, items) = openMenu(pid, control: el.native ? el.node : nil)
            for (n, item) in items.enumerated() {
                let r = ax.read(item)
                guard r.status == .ok, !r.secure, r.enabled != false, let f = r.frame, f.isUsable,
                    let label = verifier.reader.label(item, r).0
                else { continue }
                let s = MapForms.score(value, label)
                // only the rows the menu shows are clickable (and lie by the control)
                let shown = menu.map { m in m.contains(f.center.x, f.center.y) } ?? false
                if s > 0 {
                    out.append(
                        MapOption(
                            node: item, label: label, frame: f, menu: true, score: s * 1000 - n,
                            exact: s == 3,
                            reachable: shown))
                }
            }
            if !out.isEmpty { return out.sorted { $0.score > $1.score } }
        }
        guard let area = snap.area, let control = ax.read(el.node).frame else { return [] }
        let hits = ax.search(area, keys: [.anyType], text: query ?? value, visibleOnly: true, limit: 60) ?? []
        var seen = Set<AXNode>()
        for hit in hits where !verifier.reader.inField(hit) {
            guard let node = pressable(hit, control: el.node), !before.contains(node),
                seen.insert(node).inserted
            else { continue }
            let r = ax.read(node)
            guard r.status == .ok, !r.secure, r.enabled != false, let role = r.role,
                MapOptionRoles.web.contains(role),
                let f = r.frame, f.width >= 8, f.height >= 8,
                snap.visible.map({ f.intersection($0) != nil }) ?? true,
                Self.near(f, control), let label = verifier.reader.label(node, r).0
            else { continue }
            let s = MapForms.score(value, label)
            if s > 0 {
                out.append(
                    MapOption(node: node, label: label, frame: f, menu: false, score: s, exact: s == 3))
            }
        }
        return out.sorted { a, b in
            a.score != b.score ? a.score > b.score : (a.frame.y, a.frame.x) < (b.frame.y, b.frame.x)
        }
    }

    static func near(_ f: AXRect, _ control: AXRect) -> Bool {
        let gapY = max(0, max(f.y - (control.y + control.height), control.y - (f.y + f.height)))
        return gapY <= nearY && f.x < control.x + control.width + nearX && f.x + f.width > control.x - nearX
    }

    /// The hit or its nearest ancestor (<= 4 levels) listing AXPress; never the control, inside it, or past
    /// the web area.
    func pressable(_ hit: AXNode, control: AXNode) -> AXNode? {
        var node: AXNode? = hit
        var pick: AXNode?
        for _ in 0..<5 {
            guard let at = node else { break }
            if at == control { return nil }
            if ax.read(at).role == "AXWebArea" { break }
            if pick == nil, ax.actions(at)?.contains("AXPress") == true { pick = at }
            node = ax.parent(at)
        }
        guard let pick, !within(pick, control) else { return nil }
        return pick
    }

    /// The items of a native menu open in the app's focused window (a native select's popup), found by a
    /// bounded walk outside the web content.
    func menuItems(_ pid: Int32) -> [AXNode] { openMenu(pid).1 }

    /// The open native menu's frame and items.
    func openMenu(_ pid: Int32, control: AXNode? = nil) -> (AXRect?, [AXNode]) {
        // v1.29: a native pop-up's open menu is its own child (a closed one has no usable frame)
        for kid in control.flatMap({ ax.children($0, max: 4) }) ?? [] {
            let r = ax.read(kid)
            guard r.role == "AXMenu", let f = r.frame, f.isUsable else { continue }
            return (f, (ax.children(kid, max: 400) ?? []).filter { ax.read($0).role == "AXMenuItem" })
        }
        guard let window = ax.focusedWindow(ax.application(pid: pid)) else { return (nil, []) }
        var queue = ax.children(window, max: 64) ?? []
        var budget = 300
        while !queue.isEmpty, budget > 0 {
            let node = queue.removeFirst()
            budget -= 1
            let role = ax.read(node).role
            if role == "AXWebArea" { continue }
            if role == "AXMenu" {
                let items = (ax.children(node, max: 400) ?? []).filter { ax.read($0).role == "AXMenuItem" }
                return (ax.read(node).frame, items)
            }
            queue.append(contentsOf: ax.children(node, max: 64) ?? [])
        }
        return (nil, [])
    }

    /// Presses the option (a real click, re-checked like any target), then waits for the control to show it.
    func pressOption(
        _ option: MapOption, control el: MapElement, _ snap: MapSnapshot, _ passed: CuChecks.Passed,
        _ pid: Int32,
        _ timings: inout MapTimings, since v0: Int
    ) -> Verdict {
        let r = ax.read(option.node)
        guard r.status == .ok, let role = r.role else { return .failed(.stale) }
        if r.secure { return .failed(.secureField) }
        let (label, inferred) = verifier.reader.label(option.node, r)
        var names: [AXNode: String?] = [:]
        let near = verifier.reader.near(option.node, &names)
        let target = MapElement(
            id: 0, role: role, subrole: r.subrole, label: label, labelIsInferred: inferred, near: near,
            frame: option.frame, enabled: true, focused: false, selected: r.selected, expanded: nil,
            canPress: true, isSensitive: r.secure, window: 0, node: option.node)
        let judged = MapJudged(role: role, label: label, near: near, inferred: inferred, sensitive: r.secure)
        let waited = nowMs() - v0
        let before = shows(el)
        // v1.29: a native control's own open menu takes AXPress on its item (its menu window is not the page)
        let refusal =
            el.native && option.menu
            ? nativePress(target, judged, passed, pid)
            : click(target, judged, snap, passed, pid, &timings, within: option.menu ? option.frame : nil)
        if let refusal { return .failed(refusal) }
        let v1 = nowMs()
        let seen = waitFor(Self.verifyFormMs, passed) {
            MapForms.holds(shows(el), option.label) || ax.read(option.node).selected == true
        }
        if option.menu { menuClosed(el, pid, passed) }
        var verdict = Verdict(verifyMs: waited + nowMs() - v1)
        switch seen {
        case .some(true): (verdict.outcome, verdict.effect) = (.confirmed, .control)
        case .some(false): verdict.outcome = shows(el) == before ? .noEffect : .uncertain
        case .none: verdict.outcome = .uncertain
        }
        return verdict
    }

    /// A native menu fades out after its item is pressed; until it is gone from over the control the next
    /// press there would be `covered` (or swallowed). Waits up to 600 ms for the control to answer again.
    func menuClosed(_ el: MapElement, _ pid: Int32, _ passed: CuChecks.Passed) {
        guard let f = ax.read(el.node).frame, f.isUsable else { return }
        let (cx, cy) = f.center
        let parent = ax.parent(el.node)
        _ = waitFor(600, passed) { menuItems(pid).isEmpty && accepts(hitAt(pid, cx, cy), el.node, parent) }
    }

    /// A focused native select picks the option whose name is typed (its own type-ahead; no Return), then
    /// the value must read as that name.
    func typeAhead(
        _ name: String, _ el: MapElement, judged: MapJudged, _ passed: CuChecks.Passed, _ pid: Int32,
        since v0: Int
    ) -> Verdict {
        let app = ax.application(pid: pid)
        guard waitFor(300, passed, { holdsFocus(ax.focused(app), el.node) }) == true else {
            return Verdict(outcome: .noEffect, verifyMs: nowMs() - v0)
        }
        for ch in name {
            if let refusal = input.held(passed) { return .failed(refusal) }
            if let refusal = still(el, judged, pid) { return .failed(refusal) }
            if case .failure(let why) = input.stroke(.key(0), text: Array(String(ch).utf16), passed, pid) {
                return .failed(why)
            }
            world.sleepMs(Self.eventGapMs)
        }
        let seen = waitFor(Self.verifyFormMs / 2, passed) {
            ax.value(el.node, max: 400).map { MapForms.same($0, name) } ?? false
        }
        return Verdict(
            outcome: seen == true ? .confirmed : seen == nil ? .uncertain : .noEffect,
            effect: seen == true ? .control : .none, verifyMs: nowMs() - v0)
    }

    /// What the control shows: its value (a field's text, a select's option), else its label.
    func shows(_ el: MapElement) -> String? {
        let r = ax.read(el.node)
        guard r.status == .ok, !r.secure else { return nil }
        if let v = ax.value(el.node, max: 400), !v.isEmpty { return v }
        return verifier.reader.label(el.node, r).0
    }
}
