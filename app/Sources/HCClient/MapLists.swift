import Foundation
import HCAccess

/// v1.26 Lists input (docs/engine/plan.md § 10.3): the visible static texts and, for every element and text,
/// its ancestors up to 8 levels (role, subrole, frame), each ancestor read once per build. The brain finds the
/// repeated items; nothing here judges them.
extension MapReader {
    static let ancestorLevels = 8
    static let groupLimit = 1000
    static let textLimit = 300
    static let parentCacheLimit = 4000

    /// The visible static texts of the web area (never a secure field's value), unassigned to groups yet.
    func texts(_ area: AXNode) -> [(AXNode, MapText)] {
        let found =
            ax.search(area, keys: [.staticText], text: nil, visibleOnly: true, limit: Self.textLimit + 1)
            ?? []
        var out: [(AXNode, MapText)] = []
        for node in found {
            let r = ax.read(node)
            guard r.status == .ok, r.role == "AXStaticText", !r.secure, let frame = r.frame, frame.isUsable
            else { continue }
            let label = Self.clean(r.title ?? ax.value(node, max: 120))  // no control, bidi or zero-width
            guard let label else { continue }
            out.append((node, MapText(group: nil, label: label, frame: frame)))
            if out.count >= Self.textLimit { break }
        }
        return out
    }

    /// Each node's nearest ancestor id, and the ancestors (ids from 1, parents linked), stopping at `area`.
    /// `parents`: the parent links already known (from the previous build: they don't change while the node
    /// lives); the new links are added. Each ancestor is read once per build (its frame may have moved).
    func ancestry(_ nodes: [AXNode], area: AXNode, parents: inout [AXNode: AXNode]) -> (
        of: [Int?], groups: [MapGroup], cut: [Bool]
    ) {
        let (of, groups, cut, _) = ancestryIds(nodes, area: area, parents: &parents)
        return (of, groups, cut)
    }

    /// `ancestry`, and each ancestor's group id by node (v1.29: a native row is an element and an ancestor).
    func ancestryIds(_ nodes: [AXNode], area: AXNode, parents: inout [AXNode: AXNode]) -> (
        of: [Int?], groups: [MapGroup], cut: [Bool], ids: [AXNode: Int]
    ) {
        func parent(_ n: AXNode) -> AXNode? {
            if let p = parents[n] { return p }
            let p = ax.parent(n)
            if let p, parents.count < Self.parentCacheLimit { parents[n] = p }
            return p
        }
        var ids: [AXNode: Int] = [:]
        var groups: [MapGroup] = []
        var of: [Int?] = []
        var cut: [Bool] = []
        for node in nodes {
            var chain: [Int] = []
            var hit: Int?
            var broken = false
            var at = parent(node)
            var level = 0
            while let cur = at, cur != area, level < Self.ancestorLevels {
                if let id = ids[cur] {
                    hit = id
                    break
                }
                guard groups.count < Self.groupLimit else {
                    broken = true
                    break
                }
                let r = ax.read(cur)
                guard r.status == .ok, let role = r.role else {
                    broken = true
                    break
                }
                let id = groups.count + 1
                groups.append(
                    MapGroup(
                        id: id, parent: nil, role: role, subrole: r.subrole,
                        frame: r.frame ?? AXRect(x: 0, y: 0, width: 0, height: 0)))
                ids[cur] = id
                chain.append(id)
                at = parent(cur)
                level += 1
            }
            for (i, id) in chain.enumerated() {
                groups[id - 1].parent = i + 1 < chain.count ? chain[i + 1] : hit
            }
            of.append(chain.first ?? hit)
            cut.append(broken)
        }
        return (of, groups, cut, ids)
    }

    /// Whether a group chain (up to 8 levels) holds a text field, text area, search field or combo box.
    static func inField(_ group: Int?, _ groups: [MapGroup]) -> Bool {
        var at = group
        var seen = 0
        while let id = at, id >= 1, id <= groups.count, seen <= ancestorLevels {
            if MapRoles.text.contains(groups[id - 1].role) { return true }
            at = groups[id - 1].parent
            seen += 1
        }
        return false
    }

    /// Fills `snap`'s groups and texts and each element's group (the elements were read from `nodes`).
    /// Text fields never are a list item's action: their ancestry is not read.
    func addLists(_ snap: inout MapSnapshot, area: AXNode, previous: MapSnapshot?) {
        let found = texts(area)
        let wanted = snap.elements.map { !MapRoles.text.contains($0.role) && !$0.menu }
        let nodes =
            snap.elements.indices.filter { wanted[$0] }.map { snap.elements[$0].node } + found.map(\.0)
        var parents = previous?.area == area ? previous?.parents ?? [:] : [:]
        let (got, groups, cut) = ancestry(nodes, area: area, parents: &parents)
        snap.parents = parents
        var of: [Int?] = []
        var next = 0
        for keep in wanted {
            of.append(keep ? got[next] : nil)
            if keep { next += 1 }
        }
        of += got[next...]
        for i in snap.elements.indices { snap.elements[i].group = of[i] }
        let firstText = got.count - found.count
        snap.texts = found.enumerated().compactMap { i, pair in
            // security review M1: text inside a field (a draft, a typed card number) never travels, nor
            // text whose ancestry could not be read
            let group = of[snap.elements.count + i]
            if cut[firstText + i] || Self.inField(group, groups) { return nil }
            var text = pair.1
            text.group = group
            return text
        }
        snap.groups = groups
    }
}
