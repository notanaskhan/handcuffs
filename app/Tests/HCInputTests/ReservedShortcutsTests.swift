import Foundation
import HCInput
import Testing

/// F064 H2: the task-bar shortcuts, matched by the keycode a combo would post (superset on modifiers).
extension HCInputTests {
    static let presetCombos: [(String, UInt16)] = [
        ("ctrl+opt+space", 49), ("ctrl+opt+cmd+space", 49), ("ctrl+opt+cmd+t", 17),
    ]

    @Test func everyPresetIsReservedExactly() throws {
        for (text, code) in Self.presetCombos {
            let combo = try #require(KeyCombo.parse(text))
            #expect(ReservedShortcuts.isReserved(combo, keycode: code), "\(text)")
        }
    }

    @Test func aPresetPlusAnyModifierIsReserved() throws {  // K11
        for (text, code) in Self.presetCombos {
            for extra in ["shift", "fn", "cmd"] where !text.contains(extra) {
                let combo = try #require(KeyCombo.parse("\(extra)+\(text)"))
                #expect(ReservedShortcuts.isReserved(combo, keycode: code), "\(extra)+\(text)")
            }
        }
    }

    @Test func theKeycodeDecidesNotTheKeyName() throws {  // K10
        // On a layout where `y` sits on keycode 17, ctrl+opt+cmd+y presses the physical ⌃⌥⌘T hot key.
        #expect(ReservedShortcuts.isReserved(try #require(KeyCombo.parse("ctrl+opt+cmd+y")), keycode: 17))
        // And `t` on another keycode is not the hot key.
        #expect(!ReservedShortcuts.isReserved(try #require(KeyCombo.parse("ctrl+opt+cmd+t")), keycode: 16))
    }

    @Test(arguments: [("cmd+t", 17), ("ctrl+opt+t", 17), ("cmd+space", 49), ("opt+space", 49), ("cmd+n", 45)])
    func otherCombosAreNotReserved(_ text: String, _ code: UInt16) throws {
        #expect(!ReservedShortcuts.isReserved(try #require(KeyCombo.parse(text)), keycode: code))
    }
}
