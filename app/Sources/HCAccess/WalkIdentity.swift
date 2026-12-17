/// The walker's F025 hook (ADR 0008): AX paths, frame presence, window origins and child text. No backend
/// call is made here; everything comes from reads the walk already does.
extension SiblingContext {
    /// This node's path: empty for a root window (the window is excluded), else the parent's path plus
    /// `(role, index among the siblings iterated so far with that role)`. Unknown roles are `?`.
    func path(for role: String?, depth: Int) -> [AXPathStep] {
        guard depth > 0 else { return [] }
        let name = AXPathStep.normalizedRole(role)
        return parentPath + [AXPathStep(role: name, index: roleCounts[name, default: 0])]
    }

    /// Counts one iterated sibling, whatever happened to it (emitted, structural, sealed, skipped as a
    /// duplicate, cut by a cap): unknown (`nil`) roles count under `?`.
    mutating func countSibling(_ role: String?) {
        roleCounts[AXPathStep.normalizedRole(role), default: 0] += 1
    }
}

extension WalkFrame {
    var origin: WalkPoint { WalkPoint(x: x, y: y) }
}

extension WalkRow {
    mutating func identify(
        path: [AXPathStep], frame: WalkFrame?, windowOrigin: WalkPoint?, windowTitle: String?
    ) {
        axPath = path
        framePresent = frame != nil
        self.windowOrigin = windowOrigin
        self.windowTitle = windowTitle
    }
}

extension WalkSession {
    /// Rev 2.1: an unlabelled, valueless, non-secure `AXRow`/`AXCell` takes the text (value, else label) of
    /// the first non-secure static text row walked inside it. Rows after `index` are its subtree (the walk
    /// is depth-first), and their text came through the walk's own gated, capped reads.
    mutating func gatherChildText(forRowAt index: Int) {
        let row = result.rows[index]
        guard FingerprintInput.rowLikeRoles.contains(row.role), !row.secure, row.label == nil,
            row.value == nil
        else { return }
        result.rows[index].childText =
            result.rows[(index + 1)...].lazy
            .filter { $0.role == AXRoles.staticText && !$0.secure }
            .compactMap { $0.value ?? $0.label }.first
    }
}

extension FingerprintInput {
    /// The input for a walked row: window-relative frame (nil when absent), the content rule, its path.
    public init(row: WalkRow) {
        let origin = row.windowOrigin ?? WalkPoint(x: 0, y: 0)
        let frame =
            row.framePresent
            ? FingerprintInput.windowRelative(row.frame, windowX: origin.x, windowY: origin.y) : nil
        self = .row(
            role: row.role, label: row.label, value: row.secure ? nil : row.value,
            near: row.secure ? nil : row.near, childText: row.secure ? nil : row.childText, frame: frame,
            path: row.axPath, editable: row.flags.contains(.editable), secure: row.secure,
            window: row.windowTitle)
    }
}
