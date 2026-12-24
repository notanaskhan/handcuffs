import Foundation
import Testing

/// F101 G-A1/G-A3 (ADR 0032): the app supervises session trees; it never posts input, reads AX, holds a stop
/// latch or Live state, or names `--live`. Fix-it: "the app supervises session trees; input, AX, stop latch and
/// Live live in hc-client/brain (ADR 0032). F103 may allow AXIsProcessTrustedWithOptions in one file; F120 adds
/// the Live path with its own review."
@Suite struct AppGuardrailTests {
    static let appTargets = ["HCAppCore", "HCAppUI", "HCMenuBar"]
    static let forbiddenTargets = [
        "HCClient", "HCStop", "HCInput", "HCAccess", "HCReach", "HCCapture", "HCAudio", "HCTicket",
        "HCBridge",
    ]
    static let forbiddenNames = [
        "CGEvent", "postToPid", "AXUIElement", "tapCreate", "NSAppleScript", "osascript", "StopLatch",
        "LiveArming", "--live", "AXIsProcessTrusted",
    ]

    @Test func appTargetsDependOnNoSensingOrActingTarget() throws {
        let manifest = try String(
            contentsOf: AppSources.root.appendingPathComponent("../Package.swift").standardizedFileURL,
            encoding: .utf8)
        for target in Self.appTargets {
            let line = try #require(
                manifest.split(separator: "\n").first {
                    $0.contains("name: \"\(target)\"") && $0.lowercased().contains("target(")
                })
            for forbidden in Self.forbiddenTargets {
                #expect(!line.contains("\"\(forbidden)\""), "\(target) depends on \(forbidden)")
            }
        }
    }

    @Test func appSourcesImportAndNameNothingForbidden() throws {
        let files = try AppSources.files(in: Self.appTargets)
        #expect(files.count >= 10)
        for file in files {
            for forbidden in Self.forbiddenTargets {
                #expect(!file.code.contains("import \(forbidden)\n"), "\(file.path) imports \(forbidden)")
            }
            for name in Self.forbiddenNames {
                // Onboarding: the one permissions file may read (and, on a click, ask for) Accessibility.
                if name == "AXIsProcessTrusted" && file.path == OnboardingGuardrailTests.permissionsFile {
                    continue
                }
                // Phase A: the step column's hover check reads (only reads) how long ago the HID system saw a mouse
                // move; nothing else of CGEvent, and no posting, in that one file.
                let code =
                    name == "CGEvent" && file.path == Self.hoverFile
                    ? Self.hoverReads.reduce(file.code) { $0.replacingOccurrences(of: $1, with: "") }
                    : file.code
                #expect(!code.contains(name), "\(file.path) names \(name)")
            }
        }
    }

    static let hoverFile = "HCAppUI/StepHover.swift"
    static let hoverReads = ["CGEventSource.secondsSinceLastEventType(.hidSystemState", "[CGEventType]"]

    @Test func theStatusButtonTakesNoStrings() throws {  // G-A3: no untrusted text can reach it
        let ui = try AppSources.files(in: ["HCAppUI"])
        let code = ui.map(\.code).joined(separator: "\n")
        let signature = try #require(
            code.split(separator: "\n").first { $0.contains("public static func look(") })
        #expect(signature.contains("mode: Mode, phase: SessionHost.Phase"))
        #expect(!signature.contains("String"))
    }

    @Test func onlyTheLauncherSpawnsAndOnlyAppSignalsTouchesDispositions() throws {
        for file in try AppSources.files(in: Self.appTargets) {
            if file.path != "HCAppCore/RealSpawnLauncher.swift" {
                #expect(!file.code.contains("posix_spawn"), "\(file.path)")
            }
            #expect(!file.code.contains("Process("), "\(file.path)")
            if file.path != "HCMenuBar/AppSignals.swift" {
                #expect(!file.code.contains("SIG_IGN"), "\(file.path)")
            }
        }
    }
}
