import HCAccess

/// 2026-12-25 (live: an email's Send and a video's thumbnail failed): `AXUIElementCopyElementAtPosition` returns
/// the deepest element at the point, often an icon, image or text inside the control that takes the click. That
/// child has no name (the gate asked "can't read this control") and changes on hover (the pre-post check refused
/// it as stale). The judged element is the control itself: walking up from the deepest element through text,
/// images and unlabelled containers, at most `maxUp` levels, to the first actionable role. When none is found the
/// deepest element stays judged (the old behaviour). The elements passed through are kept (`inside`): at post time
/// only they, text and images may sit between the point and the control (CuIdentity.under), so a control that
/// appears later inside it is still refused. Security check (same day): a passed element with its own click
/// handler (a hidden trash `<div onclick>` inside a message link) must never be judged as the link, so the walk
/// stops at any passed element that exposes AXPress or whose actions can't be read (live probe: Chrome reports
/// AXPress on such a div and none on plain text, images and wrapper divs); only text, images and unlabelled
/// groups pass; images must be unlabelled too.
enum CuControl {
    static let maxUp = 6
    static let actionable: Set<String> = [
        "AXButton", "AXLink", "AXMenuItem", "AXMenuButton", "AXMenuBarItem", "AXCheckBox", "AXRadioButton",
        "AXPopUpButton", "AXTab", "AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXSlider",
        "AXIncrementor", "AXDisclosureTriangle", "AXSwitch", "AXToggle", "AXSegmentedControl",
    ]
    static let passThrough: Set<String> = [
        "AXStaticText", "AXImage", "AXGroup",
    ]

    static func promote(_ deepest: AXNode, _ ax: RealAXPressBackend) -> (AXNode, [AXNode]) {
        promote(
            deepest, role: { role(of: $0, ax) }, label: { label(of: $0, ax) }, parent: { parent(of: $0, ax) },
            actions: { node in (try? ax.actionNames(of: node)).flatMap { $0 } })
    }

    /// The pure walk (tests drive it with fakes).
    static func promote(
        _ deepest: AXNode, role: (AXNode) -> String?, label: (AXNode) -> String?, parent: (AXNode) -> AXNode?,
        actions: (AXNode) -> [String]?
    ) -> (AXNode, [AXNode]) {
        let first = role(deepest) ?? ""
        if actionable.contains(first) { return (deepest, []) }
        // the deepest element itself must be inert: text, or an unlabelled image or group, with no own handler
        guard passes(deepest, first, label, actions) else { return (deepest, []) }
        var passed: [AXNode] = [deepest]
        var at = deepest
        for _ in 0..<maxUp {
            guard let up = parent(at) else { break }
            let r = role(up) ?? ""
            if actionable.contains(r) { return (up, passed) }
            // a named container (a row, a card with its own label), a clickable one, or anything else stops it
            guard passes(up, r, label, actions) else { break }
            passed.append(up)
            at = up
        }
        return (deepest, [])
    }

    static func passes(
        _ node: AXNode, _ role: String, _ label: (AXNode) -> String?, _ actions: (AXNode) -> [String]?
    ) -> Bool {
        guard passThrough.contains(role) else { return false }
        if role != "AXStaticText", !(label(node) ?? "").isEmpty { return false }
        guard let names = actions(node) else { return false }  // unreadable: fail safe
        return !names.contains("AXPress")
    }

    private static func role(of node: AXNode, _ ax: RealAXPressBackend) -> String? {
        if case .string(let r)? = try? ax.attribute(node, .role, maxScalars: 64) { return r }
        return nil
    }

    private static func label(of node: AXNode, _ ax: RealAXPressBackend) -> String? {
        for attr in [AXAttr.title, .description] {
            if case .string(let s)? = try? ax.attribute(node, attr, maxScalars: 80), !s.isEmpty { return s }
        }
        return nil
    }

    private static func parent(of node: AXNode, _ ax: RealAXPressBackend) -> AXNode? {
        (try? ax.linked(node, .parent)).flatMap { $0 }
    }
}
