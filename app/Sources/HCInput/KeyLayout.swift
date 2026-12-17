import Foundation

/// F049 (contract § 2.5, Rev 2 V7, ADR 0033): which virtual keycode types a character on the **current**
/// keyboard layout. On AZERTY the ANSI keycode for `a` (0) types `q`, so a fixed ANSI table would turn
/// `cmd+a` into **cmd+q**. The layout is read for every act, never cached.
public protocol KeyLayoutSource: Sendable {
    /// The characters each keycode 0–127 types on the current layout with exactly these modifiers held
    /// (`UCKeyTranslate` with that `modifierKeyState`). Nil when there is no usable layout (no
    /// `kTISPropertyUnicodeKeyLayoutData`, a layout that isn't ASCII-capable, or the read timed out).
    func table(modifiers: Set<Modifier>) -> [UInt16: String]?
}

public enum KeyLayout {
    /// Why a combo's key could not be mapped.
    public enum Failure: Error, Equatable, Sendable {
        case noLayout
        case missing
        case ambiguous
        /// The no-modifier table and the table under the combo's modifiers disagree (e.g. "Dvorak - QWERTY
        /// Command", which swaps the layout while Command is held).
        case disagree
    }

    /// The keycode for `combo`'s key. Named keys use their fixed code on any layout. A character needs the
    /// **same, single** keycode in the no-modifier table and in the table under the combo's own modifiers.
    public static func keycode(for combo: KeyCombo, source: some KeyLayoutSource) -> Result<UInt16, Failure> {
        switch combo.key {
        case .named(_, let code): return .success(code)
        case .character(let character):
            guard let plain = source.table(modifiers: []) else { return .failure(.noLayout) }
            let bare = lookup(character, in: plain)
            if combo.modifiers.isEmpty { return bare }
            guard let held = source.table(modifiers: combo.modifiers) else { return .failure(.noLayout) }
            let withModifiers = lookup(character, in: held)
            switch (bare, withModifiers) {
            case (.success(let a), .success(let b)): return a == b ? .success(a) : .failure(.disagree)
            case (.failure(let error), _), (_, .failure(let error)): return .failure(error)
            }
        }
    }

    /// The one keycode that types `character` (case-insensitively for letters). Shift-level characters are
    /// not looked for: the wire combo is lowercase only.
    static func lookup(_ character: Character, in table: [UInt16: String]) -> Result<UInt16, Failure> {
        let want = String(character).lowercased()
        let codes = table.filter { $0.key <= 127 && $0.value.lowercased() == want }.map(\.key)
        switch codes.count {
        case 0: return .failure(.missing)
        case 1: return .success(codes[0])
        default: return .failure(.ambiguous)
        }
    }
}
