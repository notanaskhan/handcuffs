import Foundation
import HCAccess

/// Live map reading (docs/engine/plan.md § 10.1): wake the app, find its web area, run the targeted searches,
/// read each element in one batched call. Pure over `MapAX` (tests use a fake); runs on the app's own queue.
public struct MapReader: Sendable {
    public static let wakePollMs = 20
    public static let wakeMaxMs = 3000
    /// No web area at all after this long: `noWebContent` (an app that never shows one doesn't wait 3 s).
    public static let noWebMs = 400
    public static let limit = 300
    static let findBudget = 400
    static let walkBudget = 1500
    static let passA: [MapSearchKey] = [.button, .link, .control, .textField]
    static let beyondLimit = 60

    let ax: any MapAX
    let sleepMs: @Sendable (Int) -> Void
    let nowMs: @Sendable () -> Int

    public init(
        ax: any MapAX, sleepMs: @escaping @Sendable (Int) -> Void, nowMs: @escaping @Sendable () -> Int
    ) {
        self.ax = ax
        self.sleepMs = sleepMs
        self.nowMs = nowMs
    }

    /// What one build saw.
    public enum Built: Equatable, Sendable {
        case map(MapSnapshot)
        /// The app didn't answer, or a read could not complete: keep the old map, mark it stale.
        case busy
    }

    struct Page {
        var window: AXNode
        var windowFrame: AXRect?
        var title: String?
        var area: AXNode?
        var areaRead: MapRead?
    }

    /// Wake (§ 10.1): the role read, then the web area polled every 20 ms up to 3 s. v1.29: an app not known
    /// to show web content (`expectWeb` false) whose window has no page-sized web area is native at once.
    func wake(pid: Int32, expectWeb: Bool = true) -> (MapReadiness, Page?)? {
        let app = ax.application(pid: pid)
        guard ax.wake(app) else { return nil }
        let start = nowMs()
        var last: Page?
        while true {
            let page = find(app)
            last = page ?? last
            if !expectWeb, let page, !Self.isPage(page) { return (.noWebContent, page) }
            if let page, let area = page.area, let kids = ax.children(area, max: 1), !kids.isEmpty {
                return (.ready, page)
            }
            let waited = nowMs() - start
            if last?.area == nil, waited >= Self.noWebMs { return (.noWebContent, last) }
            if waited >= Self.wakeMaxMs { return (.notReady, last) }
            sleepMs(Self.wakePollMs)
        }
    }

    /// The focused window and its largest web area (breadth first, bounded; never inside a web area).
    func find(_ app: AXNode) -> Page? {
        guard let window = ax.focusedWindow(app) else { return nil }
        let windowRead = ax.read(window)
        guard windowRead.status == .ok else { return nil }
        var page = Page(window: window, windowFrame: windowRead.frame, title: windowRead.title)
        var queue: [AXNode] = ax.children(window, max: 64) ?? []
        var budget = Self.findBudget
        var best: (AXNode, MapRead)?
        while !queue.isEmpty, budget > 0 {
            let node = queue.removeFirst()
            budget -= 1
            let r = ax.read(node)
            guard r.status == .ok else { continue }
            if r.role == "AXWebArea" {
                if let f = r.frame, f.isUsable, f.area > (best?.1.frame?.area ?? -1) { best = (node, r) }
                continue
            }
            // v1.29: no web area lives inside a control, a text, a table or a menu (a native window's bulk)
            if let role = r.role,
                MapRoles.controls.contains(role) || Self.nativeOpaque.contains(role)
                    || Self.tableRoles.contains(role) || role == "AXRow"
            {
                continue
            }
            queue.append(contentsOf: ax.children(node, max: 64) ?? [])
        }
        page.area = best?.0
        page.areaRead = best?.1
        return page
    }

    /// Whether the page's web area covers enough of its window to be the page (else a native window).
    static func isPage(_ page: Page) -> Bool {
        guard page.area != nil else { return false }
        guard let w = page.windowFrame, w.isUsable, let a = page.areaRead?.frame else { return true }
        return (a.intersection(w)?.area ?? 0) >= pageShare * w.area
    }

    /// One full map: wake, then pass A (+ B with `text`, + C with `boxes`). `previous` keeps ids and the version.
    /// v1.29: `expectWeb` false (not a browser or Electron app, and the last map was not a page) maps a window
    /// without a page-sized web area natively (`buildNative`); `menus` adds the menu bar there.
    public func build(
        pid: Int32, text: String?, boxes: Bool, lists: Bool = false, beyond: Bool = false,
        previous: MapSnapshot?, menus: Bool = false, expectWeb: Bool = true
    ) -> Built {
        let start = nowMs()
        let web = expectWeb || (previous.map { !$0.native && $0.readiness == .ready } ?? false)
        guard let (readiness, page) = wake(pid: pid, expectWeb: web) else { return .busy }
        // a window with no page-sized web area (any app; a web host only after its wait): its native controls
        if readiness == .noWebContent, let page {
            // one read per element for this build (the walk, labels, `near`, lists)
            let once = MapReader(ax: MapReadCache(ax), sleepMs: sleepMs, nowMs: nowMs)
            return once.buildNative(
                pid: pid, page: page, text: text, lists: lists, menus: menus, previous: previous, start: start
            )
        }
        var snap = MapSnapshot(
            pid: pid, version: previous?.version ?? 0, fingerprint: 0, controlsFingerprint: 0, elements: [],
            readiness: readiness, url: page?.areaRead?.url, title: page?.title,
            visible: Self.visible(page), area: page?.area, stale: false, truncated: false, ms: 0, text: text,
            boxes: boxes)
        snap.lists = lists
        snap.beyond = beyond
        guard readiness == .ready, let area = page?.area else {
            snap.ms = nowMs() - start
            snap.version = (previous?.version ?? 0) + (previous?.readiness == readiness ? 0 : 1)
            return .map(snap)
        }
        guard let controls = controls(area, visible: snap.visible) else { return .busy }
        var nodes = controls
        if let text { nodes += named(area, text: text, have: Set(nodes)) }
        var beyondNodes: Set<AXNode> = []
        if let text, beyond {
            let found = namedBeyond(area, text: text, have: Set(nodes))
            beyondNodes = Set(found)
            nodes += found
        }
        if boxes { nodes += plainBoxes(area, have: Set(nodes)) }
        snap.truncated = nodes.count > Self.limit
        guard var read = elements(Array(nodes.prefix(Self.limit)), near: true, clipped: beyondNodes) else {
            return .busy
        }
        if menus {  // v1.29: the menu bar's commands (and their shortcuts) after the page's controls
            snap.menus = true
            read += menuElements(ax.application(pid: pid), text: nil, have: read).prefix(
                max(0, Self.limit - read.count))
        }
        let assigned = Self.assignIds(read, previous: previous)
        snap.elements = assigned
        snap.controlsFingerprint = MapFingerprint.of(Array(assigned.prefix(controls.count)))
        snap.fingerprint = MapFingerprint.of(assigned)
        if let previous, previous.area == area { snap.parents = previous.parents }  // kept for the next lists
        if lists { addLists(&snap, area: area, previous: previous) }
        if let previous, previous.fingerprint == snap.fingerprint, previous.readiness == .ready {
            snap.version = previous.version
        } else {
            snap.version = (previous?.version ?? 0) + 1
        }
        snap.ms = nowMs() - start
        return .map(snap)
    }

    /// Pass A only, for the no-capture refresh (§ 10.2): the controls' fingerprint, or nil (busy / no page).
    public func controlsFingerprint(_ snap: MapSnapshot) -> UInt64? {
        if snap.native { return nativeFingerprint(snap) }
        guard let area = snap.area, let nodes = controls(area, visible: snap.visible),
            let read = elements(nodes)
        else { return nil }
        return MapFingerprint.of(Self.assignIds(read, previous: snap))
    }

    static func visible(_ page: Page?) -> AXRect? {
        guard let area = page?.areaRead?.frame, area.isUsable else { return nil }
        guard let window = page?.windowFrame, window.isUsable else { return area }
        return area.intersection(window)
    }

    /// Pass A, or a bounded walk where the app has no search (nil: the app didn't answer).
    func controls(_ area: AXNode, visible: AXRect?) -> [AXNode]? {
        if let found = ax.search(area, keys: Self.passA, text: nil, visibleOnly: true, limit: Self.limit + 1)
        {
            return found
        }
        return walk(area, visible: visible)
    }

    func walk(_ area: AXNode, visible: AXRect?) -> [AXNode]? {
        var out: [AXNode] = []
        var queue = ax.children(area, max: 200) ?? []
        var budget = Self.walkBudget
        while !queue.isEmpty, budget > 0, out.count <= Self.limit {
            let node = queue.removeFirst()
            budget -= 1
            let r = ax.read(node)
            if r.status == .cannotComplete { return nil }
            guard r.status == .ok else { continue }
            if let role = r.role, MapRoles.controls.contains(role) {
                if let f = r.frame, let v = visible, f.intersection(v) == nil { continue }
                out.append(node)
                continue
            }
            queue.append(contentsOf: ax.children(node, max: 200) ?? [])
        }
        return out
    }

    /// Pass B: any element containing `text`, moved up to the nearest ancestor listing AXPress (≤ 4 levels).
    func named(_ area: AXNode, text: String, have: Set<AXNode>) -> [AXNode] {
        let found = ax.search(area, keys: [.anyType], text: text, visibleOnly: true, limit: 50) ?? []
        var out: [AXNode] = []
        var seen = have
        for hit in found {
            // AXSearchText also matches values: a field (or a password field) found only by what it holds is
            // never listed, so the map never reveals a field's content
            let own = ax.read(hit)
            let name = own.title ?? own.description ?? ""
            if inField(hit),
                !(MapRoles.text.contains(own.role ?? "") && name.localizedCaseInsensitiveContains(text))
            {
                continue  // inside a field: only the field's own name may match, never what it holds
            }
            var node: AXNode? = hit
            var pick: AXNode?
            for _ in 0..<5 {
                guard let at = node else { break }
                if seen.contains(at) {
                    pick = nil
                    break
                }
                if ax.actions(at)?.contains("AXPress") == true {
                    pick = at
                    break
                }
                node = ax.parent(at)
            }
            if pick == nil, !seen.contains(hit), let role = ax.read(hit).role,
                MapRoles.controls.contains(role)
            {
                pick = hit
            }
            if let pick, seen.insert(pick).inserted { out.append(pick) }
        }
        return out
    }

    /// Pass B beyond (v1.27): controls (pass A's kinds) whose text contains `text`, also outside the visible
    /// part, so an exact name below the fold is found and scrolled to. Chromium matches the search text on
    /// any type (a link's text child), so each hit moves up to its control (<= 4 levels). Never a field (its
    /// content is typed text, never a name).
    func namedBeyond(_ area: AXNode, text: String, have: Set<AXNode>) -> [AXNode] {
        let found =
            ax.search(area, keys: [.anyType], text: text, visibleOnly: false, limit: Self.beyondLimit) ?? []
        var out: [AXNode] = []
        var seen = have
        for hit in found {
            var node: AXNode? = hit
            for _ in 0..<5 {
                guard let at = node else { break }
                let r = ax.read(at)
                guard r.status == .ok, let role = r.role else { break }
                if r.role == "AXWebArea" { break }
                if r.secure || MapRoles.text.contains(role) { break }
                if MapRoles.controls.contains(role) || role == "AXLink" {
                    if !seen.contains(at), !inField(at) {
                        seen.insert(at)
                        out.append(at)
                    }
                    break
                }
                node = ax.parent(at)
            }
        }
        return out
    }

    /// Pass C: visible groups, images and rows that list AXPress (click handlers pass A misses).
    func plainBoxes(_ area: AXNode, have: Set<AXNode>) -> [AXNode] {
        let found = ax.search(area, keys: [.anyType], text: nil, visibleOnly: true, limit: 1000) ?? []
        var out: [AXNode] = []
        for node in found where !have.contains(node) {
            guard let role = ax.read(node).role, MapRoles.boxes.contains(role),
                ax.actions(node)?.contains("AXPress") == true, !inField(node)
            else { continue }
            out.append(node)
            if out.count >= Self.limit { break }
        }
        return out
    }

    /// One batched read per node; drops gone ones; nil when a read could not complete. `near`: also read
    /// each element's nearest named ancestor (the map build; the verifier's and refresh's passes skip it).
    /// `clipped`: nodes found outside the visible part, whose frame Chromium reports clipped to the visible
    /// edge (zero height or width there): they are kept so the brain knows which way to scroll.
    func elements(_ nodes: [AXNode], near withNear: Bool = false, clipped: Set<AXNode> = []) -> [MapElement]?
    {
        var out: [MapElement] = []
        var names: [AXNode: String?] = [:]
        for node in nodes {
            let r = ax.read(node)
            switch r.status {
            case .invalid: continue
            case .cannotComplete: return nil
            case .ok: break
            }
            guard let role = r.role, let frame = r.frame,
                frame.isUsable || (clipped.contains(node) && frame.isClippedEdge)
            else { continue }
            let (label, inferred) = label(node, r)
            var selected = r.selected
            if !r.secure, MapRoles.stateValued.contains(role), let v = ax.value(node, max: 4) {
                selected = v == "1" || v == "true"
            }
            let press =
                MapRoles.controls.contains(role) && !MapRoles.text.contains(role)
                || role == "AXLink" || MapRoles.boxes.contains(role)
            var element = MapElement(
                id: 0, role: role, subrole: r.subrole, label: label, labelIsInferred: inferred,
                frame: frame, enabled: r.enabled ?? true, focused: r.focused ?? false, selected: selected,
                expanded: r.expanded, canPress: press, isSensitive: r.secure, window: 0, node: node)
            if withNear { element.near = near(node, &names) }
            out.append(element)
        }
        return out
    }

    /// The label exactly as the map shows it (the actor re-reads it the same way before posting): title, else
    /// description, else a text's value (Chromium names text by its value), else a child's text (inferred);
    /// never a secure field's or a text field's value. Cleaned and capped like the wire form.
    func label(_ node: AXNode, _ r: MapRead) -> (String?, Bool) {
        if let own = MapReader.clean(r.title ?? r.description) { return (own, false) }
        guard let role = r.role, !r.secure else { return (nil, false) }
        if role == "AXStaticText", let text = MapReader.clean(ax.value(node, max: 120)) {
            return (text, false)
        }
        if MapRoles.text.contains(role) { return (nil, false) }
        if MapRoles.rowLike.contains(role) {  // v1.29: a native row's name is the first text in its cells
            let inside = MapReader.clean(childText(node) ?? rowText(node))
            return (inside, inside != nil)
        }
        let child = MapReader.clean(childText(node))
        return (child, child != nil)
    }

    /// The nearest named ancestor's label, at most three levels up (the AX / vision path's `near`).
    func near(_ node: AXNode, _ names: inout [AXNode: String?]) -> String? {
        var current = ax.parent(node)
        for _ in 0..<3 {
            guard let at = current else { return nil }
            let name: String?
            if let known = names[at] {
                name = known
            } else {
                let r = ax.read(at)
                // never past the page or the window (their titles are not near text)
                if r.role == "AXWebArea" || r.role == "AXWindow" { return nil }
                name = r.status == .ok ? MapReader.clean(r.title ?? r.description) : nil
                names[at] = name
            }
            if let name { return name }
            current = ax.parent(at)
        }
        return nil
    }

    /// Control and C1 characters, line separators, bidi controls and zero-width characters: never in a label
    /// (no fake lines or reordered text inside the brain's fence; the wire schema rejects them too).
    static func notText(_ s: Unicode.Scalar) -> Bool {
        let v = s.value
        return v < 0x20 || (0x7f...0x9f).contains(v) || v == 0x061c || v == 0x180e
            || (0x200b...0x200f).contains(v) || (0x2028...0x202e).contains(v) || (0x2060...0x2064).contains(v)
            || (0x2066...0x2069).contains(v) || v == 0xfeff
    }

    /// Whether a text field, text area or password field is `node` or one of its eight nearest ancestors (its
    /// text is typed content, never a label or a search hit).
    func inField(_ node: AXNode) -> Bool {
        var current: AXNode? = node
        for _ in 0..<9 {  // rich-text editors nest their text deep
            guard let at = current else { return false }
            let r = ax.read(at)
            if r.secure || MapRoles.text.contains(r.role ?? "") { return true }
            current = ax.parent(at)
        }
        return false
    }

    /// Control characters (and line separators) become spaces, then trimmed and capped at `max` scalars (the
    /// wire form; the actor compares this same form); empty is nil.
    static func clean(_ text: String?, max: Int = 120) -> String? {
        guard let text else { return nil }
        var view = String.UnicodeScalarView()
        for s in text.unicodeScalars {
            view.append(Self.notText(s) ? " " : s)
        }
        let trimmed = String(view).trimmingCharacters(in: .whitespaces)
        let capped = String(String.UnicodeScalarView(trimmed.unicodeScalars.prefix(max)))
        return capped.isEmpty ? nil : capped
    }

    /// An unnamed control's first text child (Chromium links and buttons often carry their name there).
    func childText(_ node: AXNode) -> String? {
        for child in ax.children(node, max: 4) ?? [] {
            let r = ax.read(child)
            guard r.status == .ok, !r.secure else { continue }
            if let name = r.title ?? r.description { return name }
            if r.role == "AXStaticText", let v = ax.value(child, max: 120), !v.isEmpty { return v }
        }
        return nil
    }

    /// Ids: an element with the same role, label and rounded frame as one in `previous` keeps its id.
    static func assignIds(_ elements: [MapElement], previous: MapSnapshot?) -> [MapElement] {
        var byKey: [String: [Int]] = [:]
        for e in previous?.elements ?? [] { byKey[e.key, default: []].append(e.id) }
        var used = Set<Int>()
        var next = (previous?.elements.map(\.id).max() ?? 0) + 1
        return elements.map { e in
            var e = e
            if var ids = byKey[e.key], let id = ids.first, !used.contains(id) {
                ids.removeFirst()
                byKey[e.key] = ids
                e.id = id
            } else {
                if next > 65535 { next = 1 }
                while used.contains(next) { next += 1 }
                e.id = next
                next += 1
            }
            used.insert(e.id)
            return e
        }
    }
}
