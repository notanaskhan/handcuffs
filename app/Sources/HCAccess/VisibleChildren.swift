import Foundation

/// Which children a node contributes (F023, spike background.md findings 5 and 7: offscreen rows are the
/// bulk of the cost, so the walk is visible-first).
///
/// - Tables and outlines: their header plus `AXVisibleRows`.
/// - Lists and grids: `AXVisibleChildren`, else `AXVisibleRows`.
/// - Columns: only their header; their cells are never walked.
/// - Anything else: its children.
///
/// Not visible-only (no over-claiming): web content (`AXWebArea`) and column browsers (`AXBrowser`) are
/// walked as ordinary containers, so their off-screen parts are read (bounded only by the caps and the
/// budget); and the visible-row and fallback rules filter rows, not columns, so horizontally off-screen
/// columns or cells of a visible row are still walked.
/// Every list is cut at `maxChildren` (200); a cut is flagged `.cap` (Rev 2.1). When the visible list is
/// unsupported, missing or fails, the fallback keeps the first 200 children whose frame intersects the
/// viewport. Docs (checked 2026-12-17, macOS 15.5 SDK HIServices/AXAttributeConstants.h):
/// https://developer.apple.com/documentation/applicationservices/kaxvisiblerowsattribute
/// https://developer.apple.com/documentation/applicationservices/kaxvisiblechildrenattribute
/// https://developer.apple.com/documentation/applicationservices/kaxheaderattribute
enum ChildPolicy {
    case all, headerOnly, headerAndVisibleRows, visibleChildrenFirst

    static let scrollArea = "AXScrollArea"
    static let window = "AXWindow"

    init(role: String?) {
        switch role {
        case "AXColumn": self = .headerOnly
        case "AXTable", "AXOutline": self = .headerAndVisibleRows
        case "AXList", "AXGrid": self = .visibleChildrenFirst
        default: self = .all
        }
    }
}

extension WalkSession {
    /// The viewport for this node's descendants: its own frame if it is a scroll area or a root window
    /// (taken from its row when it has one, even if that frame was unreadable; else read once here), else
    /// the one inherited from above.
    mutating func innerViewport(
        _ node: AXNode, role: String?, depth: Int, known: WalkFrame??, outer: WalkFrame?
    ) -> WalkFrame? {
        guard role == ChildPolicy.scrollArea || (depth == 0 && outer == nil) else { return outer }
        let own: WalkFrame? = if let known { known } else { readFrame(node) }
        return own ?? outer
    }

    /// The children to visit, or nil when none can be read (or the walk stopped).
    mutating func childrenToWalk(of node: AXNode, role: String?, viewport: WalkFrame?) -> [AXNode]? {
        switch ChildPolicy(role: role) {
        case .all:
            return values(node, .children).map { capped($0) }
        case .headerOnly:
            return header(of: node)
        case .headerAndVisibleRows:
            let head = header(of: node)
            if let rows = visible(node, .visibleRows) { return head + rows }
            return stopped ? nil : head + (fallback(node, viewport: viewport) ?? [])
        case .visibleChildrenFirst:
            if let children = visible(node, .visibleChildren) { return children }
            if let rows = visible(node, .visibleRows) { return rows }
            return stopped ? nil : fallback(node, viewport: viewport)
        }
    }

    /// The node's header element (`AXHeader`), if any.
    private mutating func header(of node: AXNode) -> [AXNode] {
        guard case .nodes(let nodes)? = read(node, .header) else { return [] }
        return Array(nodes.prefix(1))
    }

    /// A visible-list attribute, cut at 200; nil when unsupported, failed or stopped.
    private mutating func visible(_ node: AXNode, _ attr: AXAttr) -> [AXNode]? {
        values(node, attr).map { capped($0) }
    }

    /// The first 200 children whose frame intersects `viewport`. Each candidate costs a visit and a
    /// budgeted frame read (after its own messaging timeout); one with no readable frame is skipped and
    /// counted. With no viewport nothing can be judged visible, so every candidate is skipped and counted.
    private mutating func fallback(_ node: AXNode, viewport: WalkFrame?) -> [AXNode]? {
        guard let list = values(node, .children) else { return nil }
        let candidates = capped(list)
        guard let viewport else {
            result.unframedSkipped += candidates.count
            return []
        }
        var kept: [AXNode] = []
        for candidate in candidates {
            guard !stopped, countVisit() else { break }
            guard enter(candidate) else { continue }
            guard let frame = readFrame(candidate) else {
                if !stopped { result.unframedSkipped += 1 }
                continue
            }
            if Self.intersects(frame, viewport) { kept.append(candidate) }
        }
        return kept
    }

    /// Whether two frames share a non-empty area.
    static func intersects(_ a: WalkFrame, _ b: WalkFrame) -> Bool {
        a.w > 0 && a.h > 0 && b.w > 0 && b.h > 0 && a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h
            && b.y < a.y + a.h
    }
}
