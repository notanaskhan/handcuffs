import Foundation
import HCAccess

/// v1.29 map search options beyond § 10.1's passes: `plain` keeps named elements that list no AXPress (a
/// hover menu's trigger is often a plain text in a plain box; a drag's source and drop target are list items
/// or boxes), with `press` false so no reflex ever presses them by name; `also` is a second named search (a
/// drag's drop target) with the same passes as `text`.
public struct MapExtra: Equatable, Sendable {
    public var plain: Bool
    public var also: String?

    public init(plain: Bool = false, also: String? = nil) {
        self.plain = plain
        self.also = also
    }
}

extension MapReader {
    static let plainLimit = 40
    /// How far up an element may sit inside an embedded frame's web area (Chrome: button < web area < ...).
    static let frameDepth = 12

    /// Pass B for `extra.also`, then the plain hits of both names; returns the plain (inert) nodes added.
    func searched(_ area: AXNode, text: String?, extra: MapExtra, nodes: inout [AXNode]) -> Set<AXNode> {
        if let also = extra.also { nodes += named(area, text: also, have: Set(nodes)) }
        guard extra.plain else { return [] }
        var inert: Set<AXNode> = []
        for name in [text, extra.also].compactMap({ $0 }) {
            for node in plainNamed(area, text: name, have: Set(nodes)) where inert.insert(node).inserted {
                nodes.append(node)
            }
        }
        return inert
    }

    /// Visible elements naming `text` that are no control and not the text of a pressable control (those are
    /// pass B's already): their own node, named (title, description or a text's value). A pressable ancestor
    /// with another name is a container with a delegated handler (a sortable list): its items still count.
    /// Never inside a field, never a secure element, never a web area.
    func plainNamed(_ area: AXNode, text: String, have: Set<AXNode>) -> [AXNode] {
        let found = ax.search(area, keys: [.anyType], text: text, visibleOnly: true, limit: 50) ?? []
        var out: [AXNode] = []
        for hit in found where !have.contains(hit) {
            let r = ax.read(hit)
            guard r.status == .ok, let role = r.role, role != "AXWebArea", !r.secure,
                !MapRoles.text.contains(role), r.frame?.isUsable == true, let name = label(hit, r).0,
                !inField(hit), !ownText(hit, name, have)
            else { continue }
            out.append(hit)
            if out.count >= Self.plainLimit { break }
        }
        return out
    }

    /// Whether `node` lists AXPress itself, or its nearest pressable (or mapped) ancestor within 4 levels is
    /// named `name` too (the hit is that control's own text).
    func ownText(_ node: AXNode, _ name: String, _ have: Set<AXNode>) -> Bool {
        if have.contains(node) || ax.actions(node)?.contains("AXPress") == true { return true }
        var current = ax.parent(node)
        for _ in 0..<4 {
            guard let at = current else { return false }
            let r = ax.read(at)
            if r.role == "AXWebArea" { return false }
            if have.contains(at) || ax.actions(at)?.contains("AXPress") == true {
                return label(at, r).0 == name
            }
            current = ax.parent(at)
        }
        return false
    }

    static func visible(_ page: Page?) -> AXRect? {
        guard let area = page?.areaRead?.frame, area.isUsable else { return nil }
        guard let window = page?.windowFrame, window.isUsable else { return area }
        return area.intersection(window)
    }

    /// The plain (inert) hits lose their press; elements inside an embedded frame are marked.
    func marked(_ elements: inout [MapElement], area: AXNode, inert: Set<AXNode>) {
        for i in elements.indices where inert.contains(elements[i].node) { elements[i].canPress = false }
        markFrames(&elements, area: area)
    }

    /// Marks elements inside an embedded frame (Chromium lists each frame's own AXWebArea for
    /// AXFrameSearchKey; same-origin and cross-origin frames alike): only elements whose centre lies inside a
    /// frame's box pay the parent walk, and only an ancestor web area other than the page's own counts.
    func markFrames(_ elements: inout [MapElement], area: AXNode) {
        guard let frames = ax.search(area, keys: [.frame], text: nil, visibleOnly: false, limit: 50),
            !frames.isEmpty
        else { return }
        let boxes: [(AXNode, AXRect)] = frames.compactMap { node in
            guard node != area else { return nil }
            let r = ax.read(node)
            guard r.status == .ok, r.role == "AXWebArea", let f = r.frame, f.isUsable else { return nil }
            return (node, f)
        }
        guard !boxes.isEmpty else { return }
        for i in elements.indices {
            let c = elements[i].frame.center
            guard boxes.contains(where: { $0.1.contains(c.x, c.y) }) else { continue }
            elements[i].inFrame = insideFrame(elements[i].node, area: area)
        }
    }

    /// Whether an AXWebArea other than the page's own lies between `node` and the page.
    func insideFrame(_ node: AXNode, area: AXNode) -> Bool {
        var current = ax.parent(node)
        for _ in 0..<Self.frameDepth {
            guard let at = current, at != area else { return false }
            if ax.read(at).role == "AXWebArea" { return true }
            current = ax.parent(at)
        }
        return false
    }
}
