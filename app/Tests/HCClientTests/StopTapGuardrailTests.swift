import Foundation
import Testing

/// F035 static checks (contract "Static checks", Rev 2 item 4): where the real tap, the secure-input call,
/// the controller and the off switch may appear, and that the manual tool can only listen.
@Suite struct StopTapGuardrailTests {
    typealias Scan = LifecycleGuardrailTests

    /// Spelled in pieces so this file does not match its own scans.
    static let realTap = "Real" + "TapBackend"
    static let realSecure = "Real" + "SecureInput"
    static let offSwitch = "HC_" + "STOP_TAP"
    static let tool = "hc-stop-check/main.swift"

    @Test func noClientTestNamesARealBackend() throws {
        let tests = ClientPaths.app.appendingPathComponent("Tests")
        let enumerator = FileManager.default.enumerator(atPath: tests.path)
        var checked = 0
        while let next = enumerator?.nextObject() as? String {
            guard next.hasSuffix(".swift") else { continue }
            let text = try String(contentsOfFile: tests.path + "/" + next, encoding: .utf8)
            #expect(!text.contains(Self.realTap), "\(next)")
            #expect(!text.contains(Self.realSecure), "\(next)")
            checked += 1
        }
        #expect(checked > 50)
    }

    @Test func theRealTapIsBuiltOnlyByTheClientAndTheManualTool() throws {
        let all = try Scan.tree()
        #expect(
            Scan.hits(Self.realTap + #"\s*\("#, in: all).sorted() == ["HCClient/ClientApp.swift", Self.tool])
        #expect(Scan.hits(#"StopController\s*\("#, in: all).sorted() == ["HCClient/StopTap.swift"])
        #expect(Scan.hits(#"\.shutdown\s*\(\s*\)"#, in: all.filter { !$0.path.hasPrefix("HCStop/") }).isEmpty)
    }

    @Test func secureInputIsReadInOneFile() throws {
        let all = try Scan.tree()
        let only = ["HCClient/\(Self.realSecure).swift"]
        // F049: the keyboard-layout source imports Carbon.HIToolbox for TIS/UCKeyTranslate; F180 (ADR 0036): the
        // app's task bar shortcut (RegisterEventHotKey, pinned by TaskBarGuardrailTests G-T4). Neither reads
        // Secure Event Input (checked on the next line). ADR 0063 amendment: the menu-bar app reads it too
        // (HCMenuBar/SecureTyping.swift), only to say Live is paused; the stop tap's own read stays here and the
        // brain still refuses Live without a healthy tap.
        let app = "HCMenuBar/SecureTyping.swift"
        #expect(
            Scan.hits(#"import\s+Carbon"#, in: all).sorted()
                == (only + ["HCInput/RealKeyLayoutSource.swift", "HCMenuBar/HotkeyCarbon.swift", app])
                .sorted())
        #expect(Scan.hits("IsSecureEventInputEnabled", in: all).sorted() == (only + [app]).sorted())
    }

    @Test func theOffSwitchIsNamedInOneFile() throws {
        #expect(Scan.hits(Self.offSwitch, in: try Scan.tree()) == ["HCClient/StopTap.swift"])
    }

    /// Rev 2 item 4: the manual tool listens only: nothing that holds, releases or posts input, no raw tap.
    @Test func theManualToolCanOnlyListen() throws {
        let code = try #require(try Scan.tree().first { $0.path == Self.tool }?.code)
        #expect(code.contains("StopTapMonitor("))
        for banned in Self.toolBans {
            #expect(!code.contains(banned), "\(Self.tool) names \(banned)")
        }
    }

    static let toolBans = [
        "SessionGuard", "HeldLedger", "StopRelease", "Real" + "EventSink", "ClientApp", "import HCInput",
        "post(", "postToPid", "CGEvent", "createKeyDownTap", "StopController(", "TapOptions(",
    ]

    @Test func aPlantedPostInTheToolIsCaught() {
        let planted = "let monitor = StopTapMonitor(\nCGEvent(source: nil)?.post(tap: .cghidEventTap)"
        #expect(Self.toolBans.filter { planted.contains($0) }.sorted() == ["CGEvent", "post("])
    }

    @Test func thePackageBuildsTheToolFromTheClientOnly() throws {
        let manifest = try ClientPaths.read(ClientPaths.app.appendingPathComponent("Package.swift"))
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(
            lines.filter { $0.contains("\"hc-stop-check\"") } == [
                ".executableTarget(name: \"hc-stop-check\", dependencies: [\"HCClient\", \"HCStop\"]),"
            ])
    }
}
