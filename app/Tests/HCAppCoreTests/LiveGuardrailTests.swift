import Foundation
import Testing

/// F120 guardrails G-L3…G-L6 (contract § 1 S7), source scans over the app's own targets, with planted checks.
/// - G-L3: "HC_APP_LIVE" is named only in HCAppCore/SessionSpec.swift.
/// - G-L4: a `LiveGrant(` is built only in HCAppCore/LiveSwitchModel.swift, and only `SessionHost.goLive`
///   takes one (no other `LiveGrant` parameter).
/// - G-L5: the switch views take only mouse-down/up: no AX press (it returns false), never first responder, no
///   key equivalent, first mouse accepted (one click while handcuffs isn't active).
/// - G-L6: no Live-related fact is stored (ADR 0063: every launch starts Live from the switch model's launch
///   grant, never from a stored preference).
@Suite struct LiveGuardrailTests {
    static let targets = ["HCAppCore", "HCAppUI", "HCMenuBar"]

    static func all() throws -> [AppSources.File] { try AppSources.files(in: targets) }

    @Test func gL3TheSpawnVariableLivesInSessionSpecOnly() throws {
        let hits = try Self.all().filter { $0.code.contains("HC_APP_LIVE") }.map(\.path)
        #expect(hits == ["HCAppCore/SessionSpec.swift"])
    }

    static func builds(_ code: String) -> Bool {
        code.contains("LiveGrant(") && !code.contains("struct LiveGrant")
            || code.components(separatedBy: "LiveGrant(").count > 2
    }

    @Test func gL4GrantsAreMadeByTheSwitchModelOnly() throws {
        for file in try Self.all() where file.path != "HCAppCore/LiveSwitchModel.swift" {
            #expect(!file.code.contains("LiveGrant("), "\(file.path) builds a LiveGrant")
        }
        let takers = try Self.all().filter { $0.code.contains(": LiveGrant") }.map(\.path).sorted()
        #expect(
            takers == [
                "HCAppCore/SessionHost.swift", "HCAppCore/SessionHostLive.swift",
                "HCAppCore/SessionSpec.swift",
            ])
        #expect(Self.builds("let g = LiveGrant(id: 1)"))  // planted
    }

    @Test func gL5TheSwitchViewsTakeOnlyRealPointerClicks() throws {
        let view = try #require(try Self.all().first { $0.path == "HCAppUI/LiveSwitchView.swift" })
        #expect(view.code.contains("override public func accessibilityPerformPress() -> Bool { false }"))
        #expect(view.code.contains("override public var acceptsFirstResponder: Bool { false }"))
        #expect(
            view.code.contains("override public func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }")
        )
        #expect(view.code.contains("getIntegerValueField(.eventSourceUnixProcessID)"))
        #expect(view.code.contains("getIntegerValueField(.eventSourceStateID)"))
        for banned in ["keyEquivalent", "keyDown", "performClick", "NSButton(", "NSSwitch"] {
            #expect(!view.code.contains(banned), "the switch view names \(banned)")
        }
    }

    @Test func gL6NoLiveFactIsStored() throws {
        let pattern = try NSRegularExpression(pattern: "\"HC[A-Za-z]*Live[A-Za-z]*\"")
        var keys: Set<String> = []
        for file in try Self.all() {
            let range = NSRange(file.code.startIndex..., in: file.code)
            for match in pattern.matches(in: file.code, range: range) {
                keys.insert(String(file.code[Range(match.range, in: file.code)!]))
            }
        }
        #expect(keys.isEmpty)
        let menu = try #require(try Self.all().first { $0.path == "HCAppCore/MenuModel.swift" })
        #expect(menu.code.contains("case openLive"))  // the menu only opens the panel
        #expect(!menu.code.contains("goLive"))
    }
}
