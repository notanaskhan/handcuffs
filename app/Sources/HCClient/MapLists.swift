import Foundation
import HCAccess

/// v1.26 Lists input (docs/engine/plan.md § 10.3): the visible static texts and, for every element and text,
/// its ancestors up to 8 levels (role, subrole, frame), each ancestor read once per build. The brain finds the
/// repeated items; nothing here judges them.
extension MapReader {
    static let ancestorLevels = 8
    static let groupLimit = 1000
    static let textLimit = 300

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
            let label = (r.title ?? ax.value(node, max: 120))?.trimmingCharacters(in: .whitespacesAndNewlines)
            guard let label, !label.isEmpty else { continue }
            out.append((node, MapText(group: nil, label: label, frame: frame)))
            if out.count >= Self.textLimit { break }
        }
        return out
    }

    /// Each node's nearest ancestor id, and the ancestors (ids from 1, parents linked), stopping at `area`.
    func ancestry(_ nodes: [AXNode], area: AXNode) -> (of: [Int?], groups: [MapGroup]) {
        var ids: [AXNode: Int] = [:]
        var groups: [MapGroup] = []
        var of: [Int?] = []
        for node in nodes {
            var chain: [Int] = []
            var hit: Int?
            var at = ax.parent(node)
            var level = 0
            while let cur = at, cur != area, level < Self.ancestorLevels {
                if let id = ids[cur] {
                    hit = id
                    break
                }
                guard groups.count < Self.groupLimit else { break }
                let r = ax.read(cur)
                guard r.status == .ok, let role = r.role else { break }
                let id = groups.count + 1
                groups.append(
                    MapGroup(
                        id: id, parent: nil, role: role, subrole: r.subrole,
                        frame: r.frame ?? AXRect(x: 0, y: 0, width: 0, height: 0)))
                ids[cur] = id
                chain.append(id)
                at = ax.parent(cur)
                level += 1
            }
            for (i, id) in chain.enumerated() {
                groups[id - 1].parent = i + 1 < chain.count ? chain[i + 1] : hit
            }
            of.append(chain.first ?? hit)
        }
        return (of, groups)
    }

    /// Fills `snap`'s groups and texts and each element's group (the elements were read from `nodes`).
    func addLists(_ snap: inout MapSnapshot, area: AXNode) {
        let found = texts(area)
        let nodes = snap.elements.map(\.node) + found.map(\.0)
        let (of, groups) = ancestry(nodes, area: area)
        for i in snap.elements.indices { snap.elements[i].group = of[i] }
        snap.texts = found.enumerated().map { i, pair in
            var text = pair.1
            text.group = of[snap.elements.count + i]
            return text
        }
        snap.groups = groups
    }
}
