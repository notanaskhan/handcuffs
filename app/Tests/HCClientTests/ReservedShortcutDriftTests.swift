import HCAppCore
import HCInput
import Testing

/// F064 H2 (Rev 2 R5): the client's reserved table is exactly the task bar's presets, compared as (keycode,
/// exact modifier set) after the Carbon-bits conversion. A preset added in the app without the client fails.
struct ReservedShortcutDriftTests {
    static let carbon: [(UInt32, Modifier)] = [
        (0x0100, .command), (0x0200, .shift), (0x0800, .option), (0x1000, .control),
    ]

    /// nil when the spec has a Carbon bit the client doesn't know.
    static func entry(_ spec: HotkeySpec) -> ReservedShortcuts.Entry? {
        var bits = spec.modifiers.rawValue
        var modifiers = Set<Modifier>()
        for (bit, modifier) in carbon where bits & bit != 0 {
            modifiers.insert(modifier)
            bits &= ~bit
        }
        guard bits == 0, spec.keyCode < 128 else { return nil }
        return ReservedShortcuts.Entry(keycode: UInt16(spec.keyCode), modifiers: modifiers)
    }

    static func drift(presets: [HotkeySpec], table: [ReservedShortcuts.Entry]) -> Bool {
        let converted = presets.map(entry)
        guard !converted.contains(where: { $0 == nil }) else { return true }
        return Set(converted.compactMap { $0 }) != Set(table) || table.count != Set(table).count
    }

    /// F102: the push-to-talk presets are reserved too (the agent can never post them).
    static var allPresets: [HotkeySpec] {
        Hotkey.presets.compactMap(\.spec) + PushToTalk.presets.compactMap(\.spec)
    }

    @Test func theTableIsExactlyTheTaskBarAndPushToTalkPresets() {
        let presets = Self.allPresets
        #expect(PushToTalk.presets.compactMap(\.spec).count == 3)
        #expect(Self.entry(PushToTalk.defaultSpec).map(ReservedShortcuts.entries.contains) == true)
        #expect(!presets.isEmpty)
        #expect(!Self.drift(presets: presets, table: ReservedShortcuts.entries))
        #expect(Self.entry(Hotkey.defaultSpec).map(ReservedShortcuts.entries.contains) == true)
    }

    @Test func aSameKeycodeWithOtherModifiersIsDrift() {  // K27
        let presets = Self.allPresets
        var planted = ReservedShortcuts.entries
        guard let first = planted.first else {
            Issue.record("empty table")
            return
        }
        planted[0] = ReservedShortcuts.Entry(keycode: first.keycode, modifiers: [.command, .shift])
        #expect(Self.drift(presets: presets, table: planted))
        #expect(Self.drift(presets: presets, table: Array(ReservedShortcuts.entries.dropLast())))
    }
}
