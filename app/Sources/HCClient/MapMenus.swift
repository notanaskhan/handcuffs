import Foundation
import HCAccess

/// v1.29 native map: the app's menu bar commands ("click File > New"), each with its keyboard shortcut read
/// from the item (AXMenuItemCmdChar / CmdModifiers / CmdVirtualKey) so the planner can prefer the keys. Closed
/// menus are read without opening them (their items have empty frames); the first menu bar item is the
/// system's own menu and is never listed. Items are pressed through accessibility, never clicked.
extension MapReader {
    static let menuLimit = 250
    static let menuDepth = 2
    static let menuKids = 80

    /// The menu bar's items (`text`: only the commands whose name contains it, and the menus holding them).
    /// Security review HIGH: no window titles (a window list names every open window, a private browsing
    /// window behind the front one included): a menu's last section holding a window's title or a window
    /// mark is the window list and is dropped whole, and any item named like one of the app's windows is
    /// dropped too. The app menu's submenus (the system's Services) are never listed.
    func menuElements(_ app: AXNode, text: String?, have: [MapElement]) -> [MapElement] {
        guard let bar = ax.menuBar(app) else { return [] }
        let windows = Set(
            (ax.children(app, max: 64) ?? []).compactMap { node -> String? in
                let r = ax.read(node)
                return r.role == "AXWindow" ? Self.clean(r.title) : nil
            })
        var out: [MapElement] = []
        var names: [AXNode: String?] = [:]
        let tops = Array((ax.children(bar, max: 32) ?? []).dropFirst())  // the system's menu stays out
        for (index, top) in tops.enumerated() {
            guard out.count < Self.menuLimit else { break }
            let r = ax.read(top)
            guard r.status == .ok, r.role == "AXMenuBarItem", let title = Self.clean(r.title) else {
                continue
            }
            var found: [MapElement] = []
            let depth = index == 0 ? Self.menuDepth : 1  // the app menu: its own items only
            for menu in ax.children(top, max: 4) ?? [] where ax.read(menu).role == "AXMenu" {
                items(menu, depth: depth, text: text, windows: windows, names: &names, into: &found)
            }
            if text == nil || !found.isEmpty || title.localizedCaseInsensitiveContains(text ?? "") {
                out.append(menuElement(top, r, label: title, near: nil, keys: nil))
            }
            out += found
        }
        return Array(out.prefix(Self.menuLimit))
    }

    /// A menu's items in sections (a separator, an untitled item, starts the next one).
    func sections(_ menu: AXNode) -> [[(AXNode, MapRead, String)]] {
        var all: [[(AXNode, MapRead, String)]] = [[]]
        for item in ax.children(menu, max: Self.menuKids) ?? [] {
            let r = ax.read(item)
            guard r.status == .ok, r.role == "AXMenuItem" else { continue }
            guard let label = Self.clean(r.title) else {
                if !(all.last ?? []).isEmpty { all.append([]) }
                continue
            }
            all[all.count - 1].append((item, r, label))
        }
        return all.filter { !$0.isEmpty }
    }

    /// Whether a section lists windows: one of its items is named like a window or carries a window mark.
    func windowList(_ section: [(AXNode, MapRead, String)], windows: Set<String>) -> Bool {
        section.contains { item in
            windows.contains(item.2)
                || ax.attribute(item.0, "AXMenuItemMarkChar", max: 4).map { !$0.isEmpty } == true
        }
    }

    private func items(
        _ menu: AXNode, depth: Int, text: String?, windows: Set<String>, names: inout [AXNode: String?],
        into out: inout [MapElement]
    ) {
        var parts = sections(menu)
        if let last = parts.last, windowList(last, windows: windows) { parts.removeLast() }
        for (item, r, label) in parts.joined() where !windows.contains(label) {
            guard out.count < Self.menuLimit else { return }
            let matches = text.map { label.localizedCaseInsensitiveContains($0) } ?? true
            let sub =
                depth < Self.menuDepth
                ? (ax.children(item, max: 2) ?? []).first { ax.read($0).role == "AXMenu" } : nil
            if matches {
                out.append(menuElement(item, r, label: label, near: near(item, &names), keys: shortcut(item)))
            }
            if let sub {
                items(sub, depth: depth + 1, text: text, windows: windows, names: &names, into: &out)
            }
        }
    }

    private func menuElement(_ node: AXNode, _ r: MapRead, label: String, near: String?, keys: String?)
        -> MapElement
    {
        var e = MapElement(
            id: 0, role: r.role ?? "AXMenuItem", subrole: r.subrole, label: label, labelIsInferred: false,
            frame: r.frame.flatMap { $0.isUsable ? $0 : nil } ?? AXRect(x: 0, y: 0, width: 0, height: 0),
            enabled: r.enabled ?? true, focused: false, selected: r.selected, expanded: nil, canPress: true,
            isSensitive: false, window: 0, node: node)
        e.near = near
        e.native = true
        e.menu = true
        e.keys = keys
        return e
    }

    /// The item's shortcut in the key grammar (`KeyCombo.parse`: "cmd+shift+n"), or nil when it has none or
    /// its key has no name there (punctuation).
    func shortcut(_ item: AXNode) -> String? {
        // nearly every keyed item has a character (a named key's character is its glyph): one read for the rest
        guard let char = ax.attribute(item, "AXMenuItemCmdChar", max: 4), !char.isEmpty else { return nil }
        let virtual = ax.attribute(item, "AXMenuItemCmdVirtualKey", max: 8).flatMap { Int($0) }
        let mods = ax.attribute(item, "AXMenuItemCmdModifiers", max: 8).flatMap { Int($0) } ?? 0
        return Self.keys(char: char, virtualKey: virtual, modifiers: mods)
    }

    /// Named keys by their virtual keycode (kVK_*; the names `KeyCombo` parses).
    static let keyNames: [Int: String] = [
        36: "return", 48: "tab", 49: "space", 51: "delete", 53: "esc", 117: "forwarddelete", 115: "home",
        119: "end", 116: "pageup", 121: "pagedown", 123: "left", 124: "right", 125: "down", 126: "up",
        122: "f1", 120: "f2", 99: "f3", 118: "f4", 96: "f5", 97: "f6", 98: "f7", 100: "f8", 101: "f9",
        109: "f10", 103: "f11", 111: "f12",
    ]

    /// AXMenuItemCmdModifiers: shift 1, option 2, control 4, no command 8 (Carbon's kMenu*Modifier bits).
    static func keys(char: String?, virtualKey: Int?, modifiers: Int) -> String? {
        var key: String?
        if let virtualKey, let name = keyNames[virtualKey] {
            key = name
        } else if let char, char.unicodeScalars.count == 1, let s = char.unicodeScalars.first, s.isASCII,
            s.properties.isAlphabetic || ("0"..."9").contains(Character(s))
        {
            key = String(char).lowercased()
        } else if char == " " {
            key = "space"
        }
        guard let key else { return nil }
        var parts: [String] = []
        if modifiers & 8 == 0 { parts.append("cmd") }
        if modifiers & 4 != 0 { parts.append("ctrl") }
        if modifiers & 2 != 0 { parts.append("opt") }
        if modifiers & 1 != 0 { parts.append("shift") }
        guard !parts.isEmpty || keyNames.values.contains(key) else { return nil }  // never a bare letter
        return (parts + [key]).joined(separator: "+")
    }
}
