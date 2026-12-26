import Foundation
import HCAccess

/// v1.29 native map (docs/engine/plan.md § 5 Release 3 item 1): a window without a page-sized web area (an
/// AppKit or SwiftUI app) is mapped by a bounded breadth-first walk of its controls (buttons, links, fields,
/// pop-ups, checkboxes, tabs, toolbars, table and outline rows), each read once with the per-element timeout,
/// within a node budget and a wall-clock deadline. Small embedded web areas add their own pass A. Read-only.
extension MapReader {
    static let nativeBudget = 600
    static let nativeDeadlineMs = 800
    /// The verifier's walk (every poll) gets less time; a walk cut by time has no fingerprint (it would differ
    /// from poll to poll by where it stopped).
    static let verifyDeadlineMs = 300
    static let nativeKids = 64
    static let nativeRows = 60
    /// A web area covering this share of the window or more is the page (the web map); a smaller one is a
    /// part of a native window.
    static let pageShare = 0.6
    static let nativeTextDepth = 3

    /// Roles a native walk never goes into (their insides are not controls, or are read elsewhere).
    static let nativeOpaque: Set<String> = [
        "AXWebArea", "AXScrollBar", "AXValueIndicator", "AXMenuBar", "AXMenu", "AXStaticText", "AXImage",
        "AXColumn",
    ]
    /// Native controls beyond pass A's kinds.
    static let nativeExtra: Set<String> = ["AXRow", "AXDateField", "AXColorWell", "AXStepper"]
    static let tableRoles: Set<String> = ["AXTable", "AXOutline", "AXList", "AXBrowser"]
    static let menuOwners: Set<String> = ["AXPopUpButton", "AXMenuButton", "AXComboBox"]

    struct NativeWalk {
        var controls: [AXNode] = []
        var texts: [(AXNode, MapText)] = []
        var webAreas: [AXNode] = []
        var tables: [AXNode] = []
        /// Cut by the node budget.
        var truncated = false
        /// Cut by the deadline (never compared as a fingerprint).
        var late = false
    }

    /// The window's controls, breadth first; rows are items and are also gone into (a row can hold a
    /// checkbox). Off-screen parts of a scroll area are skipped; tables give their visible rows only. A read
    /// that times out skips that element (an app's remote views may never answer).
    func nativeWalk(_ window: AXNode, frame: AXRect?, texts wantTexts: Bool, deadlineMs: Int) -> NativeWalk {
        var walk = NativeWalk()
        let start = nowMs()
        var queue: [(AXNode, AXRect?)] = (ax.children(window, max: Self.nativeKids) ?? []).map { ($0, frame) }
        var head = 0
        var budget = Self.nativeBudget
        while head < queue.count {
            if budget <= 0 {
                walk.truncated = true
                break
            }
            if nowMs() - start > deadlineMs {
                walk.late = true
                walk.truncated = true
                break
            }
            let (node, clip) = queue[head]
            head += 1
            budget -= 1
            let r = ax.read(node)
            guard r.status == .ok, let role = r.role else { continue }
            if role == "AXWebArea" {
                walk.webAreas.append(node)
                continue
            }
            if let f = r.frame, f.isUsable, let clip, f.intersection(clip) == nil { continue }
            let isControl = MapRoles.controls.contains(role) || Self.nativeExtra.contains(role)
            if isControl, r.frame?.isUsable == true { walk.controls.append(node) }
            if role == "AXStaticText", wantTexts, !r.secure, let f = r.frame, f.isUsable,
                let label = Self.clean(r.title ?? ax.value(node, max: 120))
            {
                walk.texts.append((node, MapText(group: nil, label: label, frame: f)))
            }
            if Self.menuOwners.contains(role) {  // an open pop-up's menu: its items, wherever it shows
                for kid in ax.children(node, max: 4) ?? [] {
                    let k = ax.read(kid)
                    guard k.role == "AXMenu", k.frame?.isUsable == true else { continue }
                    for item in ax.children(kid, max: Self.nativeKids) ?? [] { queue.append((item, nil)) }
                }
            }
            if Self.nativeOpaque.contains(role) || (isControl && role != "AXRow") { continue }
            var inner = clip
            if role == "AXScrollArea", let f = r.frame, f.isUsable {
                inner = clip.map { $0.intersection(f) } ?? f
            }
            var kids: [AXNode]?
            if Self.tableRoles.contains(role) {
                walk.tables.append(node)
                kids = ax.nodes(node, "AXVisibleRows", max: Self.nativeRows)
                if let rows = kids, rows.isEmpty { kids = nil }
            }
            for kid in kids ?? ax.children(node, max: Self.nativeKids) ?? [] where queue.count < budget * 4 {
                queue.append((kid, inner))
            }
        }
        return walk
    }

    /// The first text inside a row or cell (a few levels down): its static text value, else a child's name.
    func rowText(_ node: AXNode, depth: Int = MapReader.nativeTextDepth) -> String? {
        guard depth > 0 else { return nil }
        for child in ax.children(node, max: 8) ?? [] {
            let r = ax.read(child)
            guard r.status == .ok, !r.secure, let role = r.role, !MapRoles.text.contains(role) else {
                continue
            }
            if role == "AXStaticText", let v = Self.clean(r.title ?? ax.value(child, max: 120)) { return v }
            if let name = Self.clean(r.title ?? r.description), role != "AXImage" { return name }
            if let deeper = rowText(child, depth: depth - 1) { return deeper }
        }
        return nil
    }

    /// The native map of `page`'s window (`expectWeb` false and no page-sized web area).
    func buildNative(
        pid: Int32, page: Page, text: String?, lists: Bool, menus: Bool, previous: MapSnapshot?, start: Int
    ) -> Built {
        var snap = MapSnapshot(
            pid: pid, version: previous?.version ?? 0, fingerprint: 0, controlsFingerprint: 0, elements: [],
            readiness: .ready, url: nil, title: page.title, visible: page.windowFrame, area: page.window,
            stale: false, truncated: false, ms: 0, text: text, boxes: false)
        snap.native = true
        snap.lists = lists
        snap.menus = menus
        let walk = nativeWalk(
            page.window, frame: page.windowFrame, texts: lists, deadlineMs: Self.nativeDeadlineMs)
        guard var controls = elements(Array(walk.controls.prefix(Self.limit)), near: true) else {
            return .busy
        }
        for i in controls.indices { controls[i].native = true }
        var all = controls
        // a small web area inside the window (a help pane, a form): its own pass A, clicked for real
        for area in walk.webAreas.prefix(4) where all.count < Self.limit {
            let found =
                ax.search(area, keys: Self.passA, text: nil, visibleOnly: true, limit: Self.limit) ?? []
            all += elements(Array(found.prefix(Self.limit - all.count)), near: true) ?? []
        }
        if menus || text != nil {
            let app = ax.application(pid: pid)
            let commands = menuElements(app, text: menus ? nil : text, have: all)
            all += commands.prefix(max(0, Self.limit - all.count))
        }
        snap.truncated = walk.truncated || all.count >= Self.limit
        if all.isEmpty { snap.readiness = .noWebContent }  // nothing to act on: the screenshot's
        let assigned = Self.assignIds(all, previous: previous?.native == true ? previous : nil)
        snap.elements = assigned
        snap.controlsFingerprint = MapFingerprint.of(Array(assigned.prefix(controls.count)))
        snap.fingerprint = MapFingerprint.of(assigned)
        if lists { addNativeLists(&snap, walk: walk, window: page.window, previous: previous) }
        if let previous, previous.native, previous.fingerprint == snap.fingerprint {
            snap.version = previous.version
        } else {
            snap.version = (previous?.version ?? 0) + 1
        }
        snap.ms = nowMs() - start
        return .map(snap)
    }

    /// Lists over a native window: the walk's texts and every element's ancestry up to the window.
    func addNativeLists(_ snap: inout MapSnapshot, walk: NativeWalk, window: AXNode, previous: MapSnapshot?) {
        let found = Array(walk.texts.prefix(Self.textLimit))
        let wanted = snap.elements.map { !MapRoles.text.contains($0.role) && !$0.menu }
        let nodes =
            snap.elements.indices.filter { wanted[$0] }.map { snap.elements[$0].node } + found.map(\.0)
        var parents = previous?.area == window ? previous?.parents ?? [:] : [:]
        let (got, groups, cut, ids) = ancestryIds(nodes, area: window, parents: &parents)
        snap.parents = parents
        var next = 0
        for i in snap.elements.indices where wanted[i] {
            // a row that holds texts is also their ancestor: the element is that group's item, not a sibling
            snap.elements[i].group = ids[snap.elements[i].node] ?? got[next]
            next += 1
        }
        snap.texts = found.enumerated().compactMap { i, pair in
            let group = got[next + i]
            if cut[next + i] || Self.inField(group, groups) { return nil }
            var text = pair.1
            text.group = group
            return text
        }
        snap.groups = groups
    }

    /// The native controls' fingerprint for the no-capture refresh (nil: cut by time, or unreadable).
    func nativeFingerprint(_ snap: MapSnapshot) -> UInt64? {
        guard let window = snap.area else { return nil }
        let once = MapReader(ax: MapReadCache(ax), sleepMs: sleepMs, nowMs: nowMs)
        let walk = once.nativeWalk(
            window, frame: snap.visible, texts: false, deadlineMs: Self.nativeDeadlineMs)
        guard !walk.late, let read = once.elements(Array(walk.controls.prefix(Self.limit))) else {
            return nil
        }
        return MapFingerprint.of(Self.assignIds(read, previous: snap))
    }
}
