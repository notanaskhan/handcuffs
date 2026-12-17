import Foundation

/// F049: one `keys` combo from the wire (`^[a-z0-9+]{1,40}$`): modifiers plus exactly one key.
///
/// Modifier names: `cmd`, `shift`, `opt` / `alt`, `ctrl`, `fn`. The key is a named key (fixed virtual
/// keycode, the same on every layout) or one character `a-z` / `0-9`, which `KeyLayout` maps through the
/// current keyboard layout. Anything else (no key, two keys, a repeated modifier, an unknown name) is nil:
/// the executor answers `failed/unsupported` before any post.
public struct KeyCombo: Equatable, Sendable {
    public enum Key: Equatable, Hashable, Sendable {
        /// A named key with its fixed virtual keycode (`kVK_*` from HIToolbox Events.h).
        case named(String, UInt16)
        /// One printable character, mapped through the keyboard layout.
        case character(Character)
    }

    public var modifiers: Set<Modifier>
    public var key: Key

    public init(modifiers: Set<Modifier>, key: Key) {
        self.modifiers = modifiers
        self.key = key
    }

    static let modifierNames: [String: Modifier] = [
        "cmd": .command, "shift": .shift, "opt": .option, "alt": .option, "ctrl": .control, "fn": .function,
    ]

    /// kVK_Return 36, kVK_Tab 48, kVK_Space 49, kVK_Delete 51, kVK_Escape 53, kVK_ForwardDelete 117,
    /// kVK_Home 115, kVK_End 119, kVK_PageUp 116, kVK_PageDown 121, arrows 123–126, F1–F12.
    public static let namedKeys: [String: UInt16] = [
        "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51, "esc": 53,
        "escape": 53, "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
        "left": 123, "right": 124, "down": 125, "up": 126,
        "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101,
        "f10": 109, "f11": 103, "f12": 111,
    ]

    public static let arrowNames: Set<String> = ["left", "right", "down", "up"]

    public static func parse(_ combo: String) -> KeyCombo? {
        guard (1...40).contains(combo.utf8.count),
            combo.utf8.allSatisfy({ (0x61...0x7A).contains($0) || (0x30...0x39).contains($0) || $0 == 0x2B })
        else { return nil }
        let parts = combo.split(separator: "+", omittingEmptySubsequences: false).map(String.init)
        guard !parts.contains(where: \.isEmpty), let last = parts.last else { return nil }
        var modifiers = Set<Modifier>()
        for name in parts.dropLast() {
            guard let modifier = modifierNames[name], modifiers.insert(modifier).inserted else { return nil }
        }
        if let code = namedKeys[last] { return KeyCombo(modifiers: modifiers, key: .named(last, code)) }
        guard last.count == 1, let character = last.first, modifierNames[last] == nil else { return nil }
        return KeyCombo(modifiers: modifiers, key: .character(character))
    }

    /// The key's name for matching (`a`, `esc`, `f5`, …).
    public var keyName: String {
        switch key {
        case .named(let name, _): name
        case .character(let character): String(character)
        }
    }

    /// True for the function keys F1–F12.
    public var isFunctionKey: Bool {
        guard case .named(let name, _) = key, name.hasPrefix("f"), name.count >= 2 else { return false }
        return Int(name.dropFirst()).map { (1...12).contains($0) } ?? false
    }

    public var isArrow: Bool { Self.arrowNames.contains(keyName) }
}

/// F049 (contract § 2.6, Rev 2 V6): combos that can reach another app or the system. Refused always (Live,
/// Private mode or not) with `wrong_app`. Matching is a **superset** match: a combo is refused when its key
/// equals an entry's key and its modifier set contains the entry's modifiers, so `cmd+opt+shift+q` (contains
/// `cmd+shift+q`) is refused too. `ARROW` and `FKEY` stand for any arrow or any F1–F12; an entry whose key
/// is `*` (here only `fn`) matches every key. `cmd+q` and `cmd+w` are not here: the gate's confirm rules
/// cover quit and close (S-4).
public enum SystemCombos {
    public struct Entry: Equatable, Sendable {
        public var modifiers: Set<Modifier>
        public var key: String
    }

    static func entry(_ text: String) -> Entry {
        let parts = text.split(separator: "+").map(String.init)
        let modifiers = Set(parts.dropLast().compactMap { KeyCombo.modifierNames[$0] })
        return Entry(modifiers: modifiers, key: parts.last ?? "")
    }

    /// The one list (guardrail: no other file lists system combos).
    public static let entries: [Entry] = [
        "cmd+tab", "cmd+shift+tab", "cmd+`", "cmd+space", "ctrl+space", "ctrl+ARROW", "fn+*",
        "cmd+opt+esc", "cmd+ctrl+q", "cmd+shift+q", "cmd+opt+d", "cmd+shift+3", "cmd+shift+4",
        "cmd+shift+5", "cmd+ctrl+f", "cmd+h", "cmd+opt+h", "cmd+m", "cmd+opt+m", "ctrl+FKEY",
        "cmd+ctrl+space", "cmd+opt+space", "cmd+f5", "cmd+opt+f5", "cmd+opt+8", "cmd+opt+ctrl+8",
        "cmd+ctrl+d",
        // F049 security review LOW 7: Mission Control (f11), Space switching (ctrl+1…9), Touch Bar shot.
        "f11", "ctrl+1", "ctrl+2", "ctrl+3", "ctrl+4", "ctrl+5", "ctrl+6", "ctrl+7", "ctrl+8", "ctrl+9",
        "cmd+shift+6",
    ].map(entry)

    public static func isSystem(_ combo: KeyCombo) -> Bool {
        entries.contains { entry in
            guard entry.modifiers.isSubset(of: combo.modifiers) else { return false }
            switch entry.key {
            case "*": return true
            case "ARROW": return combo.isArrow
            case "FKEY": return combo.isFunctionKey
            default: return entry.key == combo.keyName
            }
        }
    }
}
