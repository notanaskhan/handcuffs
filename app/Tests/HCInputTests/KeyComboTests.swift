import HCInput
import Testing

/// F049 § 2.5-2.6, Rev 2 V6/V7: combo parsing, system combos (superset match) and layout-aware keycodes.
struct KeyComboTests {
    @Test func parsesModifiersAndOneKey() {
        #expect(
            KeyCombo.parse("cmd+shift+n") == KeyCombo(modifiers: [.command, .shift], key: .character("n")))
        #expect(KeyCombo.parse("return") == KeyCombo(modifiers: [], key: .named("return", 36)))
        #expect(KeyCombo.parse("opt+left")?.modifiers == [.option])
        #expect(KeyCombo.parse("alt+f5")?.isFunctionKey == true)
    }

    @Test(arguments: ["", "cmd", "cmd+", "+a", "cmd+cmd+a", "a+b", "cmd+shift", "ctrl+abc", "Cmd+a", "cmd+é"])
    func rejectsAnythingElse(_ combo: String) {
        #expect(KeyCombo.parse(combo) == nil)
    }

    static let system = [
        "cmd+tab", "cmd+shift+tab", "cmd+space", "ctrl+space", "ctrl+left", "ctrl+up", "fn+a", "cmd+opt+esc",
        "cmd+ctrl+q", "cmd+shift+q", "cmd+opt+d", "cmd+shift+3", "cmd+shift+4", "cmd+shift+5", "cmd+ctrl+f",
        "cmd+h", "cmd+opt+h", "cmd+m", "cmd+opt+m", "ctrl+f1", "ctrl+f12", "cmd+ctrl+space", "cmd+opt+space",
        "cmd+f5", "cmd+opt+f5", "cmd+opt+8", "cmd+opt+ctrl+8", "cmd+ctrl+d",
        // Security review LOW 7: Mission Control, Space switching, the Touch Bar screenshot.
        "f11", "ctrl+1", "ctrl+2", "ctrl+3", "ctrl+4", "ctrl+5", "ctrl+6", "ctrl+7", "ctrl+8", "ctrl+9",
        "cmd+shift+6",
    ]

    @Test(arguments: system)
    func everyListedComboIsSystem(_ combo: String) throws {
        #expect(SystemCombos.isSystem(try #require(KeyCombo.parse(combo))))
    }

    /// Superset matching: an extra modifier never escapes the list (mutant M41).
    @Test(arguments: [
        "cmd+opt+shift+q", "cmd+opt+shift+esc", "cmd+shift+tab", "shift+ctrl+right", "cmd+opt+h",
        "shift+f11", "cmd+f11", "ctrl+shift+3", "ctrl+opt+9", "cmd+shift+opt+6",
    ])
    func supersetsAreSystem(_ combo: String) throws {
        #expect(SystemCombos.isSystem(try #require(KeyCombo.parse(combo))))
    }

    @Test(arguments: [
        "cmd+q", "cmd+w", "cmd+t", "cmd+l", "cmd+n", "cmd+a", "shift+a", "return", "left", "esc",
    ])
    func ordinaryCombosPass(_ combo: String) throws {
        #expect(!SystemCombos.isSystem(try #require(KeyCombo.parse(combo))))
    }
}

final class TableLayout: KeyLayoutSource, @unchecked Sendable {
    let plain: [UInt16: String]?
    let held: [UInt16: String]?

    init(_ plain: [UInt16: String]?, held: [UInt16: String]? = nil) {
        self.plain = plain
        self.held = held
    }

    func table(modifiers: Set<Modifier>) -> [UInt16: String]? { modifiers.isEmpty ? plain : (held ?? plain) }
}

struct KeyLayoutTests {
    static let ansi: [UInt16: String] = [0: "a", 12: "q", 45: "n", 11: "b"]

    func code(_ combo: String, _ layout: TableLayout) -> Result<UInt16, KeyLayout.Failure> {
        KeyLayout.keycode(for: KeyCombo.parse(combo)!, source: layout)
    }

    @Test func ansiAndAzerty() {
        #expect(code("cmd+a", TableLayout(Self.ansi)) == .success(0))
        let azerty: [UInt16: String] = [0: "q", 12: "a", 45: "n"]
        #expect(code("cmd+a", TableLayout(azerty)) == .success(12))
        #expect(code("cmd+q", TableLayout(azerty)) == .success(0))
    }

    @Test func modifierTableMustAgree() {
        let swapped: [UInt16: String] = [0: "b", 11: "a", 12: "q", 45: "n"]
        #expect(code("cmd+a", TableLayout(Self.ansi, held: swapped)) == .failure(.disagree))
        #expect(code("a", TableLayout(Self.ansi, held: swapped)) == .success(0))  // no modifiers: plain only
    }

    @Test func missingAmbiguousOrNoLayoutIsRefused() {
        #expect(code("cmd+z", TableLayout(Self.ansi)) == .failure(.missing))
        #expect(code("cmd+a", TableLayout([0: "a", 1: "A"])) == .failure(.ambiguous))
        #expect(code("cmd+a", TableLayout(nil)) == .failure(.noLayout))
    }

    @Test func namedKeysNeedNoLayout() {
        #expect(code("return", TableLayout(nil)) == .success(36))
        #expect(code("cmd+left", TableLayout(nil)) == .success(123))
        #expect(code("esc", TableLayout(nil)) == .success(53))
    }
}
