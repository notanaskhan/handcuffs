import Foundation
import HCAccess

/// The live map's searches beyond pass A (docs/engine/plan.md § 10.1): the bounded walk where an app has no
/// search, pass B (a named search, also outside the visible part) and pass C (plain clickable boxes).
extension MapReader {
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
}
