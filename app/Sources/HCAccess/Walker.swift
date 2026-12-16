import Foundation

/// Depth-first accessibility walk of one app's windows into rows (plan.md section 4.1, contract F022).
public enum Walker {
    public static func walk(pid: pid_t, backend: some AXBackend, limits: WalkLimits = WalkLimits())
        -> WalkResult
    {
        var session = WalkSession(backend: backend, limits: limits)
        let windows: [AXNode]
        do {
            windows = try backend.rootWindows(pid: pid)
        } catch {
            return WalkResult(rows: [], truncated: false, errors: 1)
        }
        var siblings = SiblingContext(parentLabel: nil)
        for window in windows where !session.stopped {
            session.visit(window, depth: 0, context: &siblings)
        }
        return session.result
    }
}

/// What preceding siblings and the parent offer as `near` text for an unlabelled element.
struct SiblingContext {
    let parentLabel: String?
    var precedingText: String?

    init(parentLabel: String?) {
        self.parentLabel = parentLabel
    }

    var near: String? { precedingText ?? parentLabel }
}

/// Mutable state of one walk. Recursion depth is bounded by `limits.maxDepth`.
struct WalkSession<Backend: AXBackend> {
    let backend: Backend
    let limits: WalkLimits
    var result = WalkResult()
    var visits = 0
    var visited = Set<AXNode>()
    var stopped = false

    init(backend: Backend, limits: WalkLimits) {
        self.backend = backend
        self.limits = limits
    }

    /// Visits one node and its subtree, then records the text it offers to later siblings.
    mutating func visit(_ node: AXNode, depth: Int, context: inout SiblingContext) {
        guard !stopped else { return }
        guard depth < limits.maxDepth, visits < limits.maxVisits else {
            result.truncated = true
            if visits >= limits.maxVisits { stopped = true }
            return
        }
        guard visited.insert(node).inserted else { return }
        visits += 1

        // Role and subrole are both read before anything else. A subrole that is secure, or that
        // can't be read, seals the subtree: a secure field's children may hold its text.
        let role = read(node, .role)
        let subrole = read(node, .subrole)
        let subroleUnsafe = subrole == nil || subrole == .string(AXRoles.secure)
        guard let role else {
            // Role failed: skip the row; walk the subtree unless sealed (Rev 2 item 3 + security carve-out).
            if subroleUnsafe {
                sealChildren(of: node)
            } else {
                walkChildren(of: node, label: nil, depth: depth)
            }
            return
        }
        let rawRole: String? = if case .string(let text) = role { text } else { nil }
        let secure = subroleUnsafe || rawRole == AXRoles.secure
        let label = resolveLabel(node)
        if let rawRole {
            let roleName = AXRoles.normalized(rawRole)
            let emit = !(AXRoles.structural.contains(roleName) && label == nil)
            if emit {
                guard result.rows.count < limits.maxRows else {
                    result.truncated = true
                    stopped = true
                    return
                }
                let row = makeRow(node, role: roleName, label: label, secure: secure, near: context.near)
                result.rows.append(row)
                if let offered = offeredText(row) { context.precedingText = offered }
            }
        }
        if secure {
            sealChildren(of: node)
        } else {
            walkChildren(of: node, label: label, depth: depth)
        }
    }

    /// Counts a secure node's direct children without visiting them (no attribute of theirs is read).
    private mutating func sealChildren(of node: AXNode) {
        guard !stopped, case .nodes(let children)? = read(node, .children) else { return }
        result.secureChildrenSkipped += children.count
    }

    private mutating func walkChildren(of node: AXNode, label: String?, depth: Int) {
        guard !stopped, case .nodes(let children)? = read(node, .children) else { return }
        var siblings = SiblingContext(parentLabel: label)
        for child in children where !stopped {
            visit(child, depth: depth + 1, context: &siblings)
        }
    }

    /// One attribute read. A thrown failure counts an error and yields nil.
    private mutating func read(_ node: AXNode, _ attr: AXAttr) -> AXAttrValue? {
        do {
            return try backend.attribute(node, attr)
        } catch {
            result.errors += 1
            return nil
        }
    }

    /// title > description > help, first non-empty after trimming.
    private mutating func resolveLabel(_ node: AXNode) -> String? {
        for attr in [AXAttr.title, .description, .help] {
            if let value = read(node, attr), let label = WalkNormalize.label(value) {
                return label
            }
        }
        return nil
    }

    /// Builds the row. `secure` was decided from role and subrole before this; it fails closed.
    private mutating func makeRow(
        _ node: AXNode, role: String, label: String?, secure: Bool, near: String?
    ) -> WalkRow {
        var row = WalkRow(role: role, label: label, secure: secure)
        if !secure, AXRoles.carriesValue.contains(role), let value = read(node, .value) {
            row.value = WalkNormalize.value(value, role: role)
        }
        if label == nil, AXRoles.wantsNear.contains(role) {
            row.near = near
        }
        row.frame = readFrame(node)
        row.flags = readFlags(node, role: role, secure: secure)
        return row
    }

    private mutating func readFrame(_ node: AXNode) -> WalkFrame {
        guard case .rect(let rect)? = read(node, .frame) else { return .zero }
        guard let frame = WalkNormalize.frame(rect) else {
            result.errors += 1
            return .zero
        }
        return frame
    }

    private mutating func readFlags(_ node: AXNode, role: String, secure: Bool) -> [WalkFlag] {
        var flags: [WalkFlag] = []
        for flag in WalkFlag.allCases {
            switch flag {
            case .enabled: if read(node, .enabled) == .bool(true) { flags.append(flag) }
            case .focused: if read(node, .focused) == .bool(true) { flags.append(flag) }
            case .selected: if read(node, .selected) == .bool(true) { flags.append(flag) }
            case .expanded: if read(node, .expanded) == .bool(true) { flags.append(flag) }
            case .editable:
                if !secure, AXRoles.text.contains(role), settable(node, .value) { flags.append(flag) }
            }
        }
        return flags
    }

    private mutating func settable(_ node: AXNode, _ attr: AXAttr) -> Bool {
        do {
            return try backend.isSettable(node, attr)
        } catch {
            result.errors += 1
            return false
        }
    }

    /// Text a row offers as `near` to later siblings: static text value or label, or a labelled group's label.
    private func offeredText(_ row: WalkRow) -> String? {
        if row.secure { return nil }
        if row.role == AXRoles.staticText {
            return row.value.flatMap { WalkNormalize.label(.string($0)) } ?? row.label
        }
        return AXRoles.structural.contains(row.role) ? row.label : nil
    }
}
