import Foundation
import Testing

/// Onboarding: the app reads macOS permissions in one file and never shows the Accessibility, Input
/// Monitoring or Screen Recording prompts (those rows open System Settings, from a click). The one ask is the
/// existing microphone request, from a click (the model's `.ask`, returned only by `permissionClicked`).
@Suite struct OnboardingGuardrailTests {
    static let permissionsFile = "HCMenuBar/SystemPermissions.swift"
    static let wiringFile = "HCMenuBar/OnboardingWiring.swift"
    static let reads = [
        "AXIsProcessTrusted()", "CGPreflightListenEventAccess", "CGPreflightScreenCaptureAccess",
    ]
    /// The system prompts for the three non-microphone permissions: never in the app (Settings instead).
    static let prompts = [
        "AXIsProcessTrustedWithOptions", "CGRequestListenEventAccess", "CGRequestScreenCaptureAccess",
        "AXTrustedCheckOptionPrompt",
    ]

    /// The names TaskBarGuardrailTests' G-T4 list bans everywhere else: the permissions file may read.
    static func allows(_ name: String, in path: String) -> Bool {
        path == permissionsFile && reads.contains(name)
    }

    @Test func permissionReadsLiveInOneFileAndNothingPrompts() throws {
        for file in try AppSources.files(in: AppGuardrailTests.appTargets) {
            for name in Self.prompts { #expect(!file.code.contains(name), "\(file.path) names \(name)") }
            guard file.path != Self.permissionsFile else { continue }
            for name in Self.reads + ["AXIsProcessTrusted", "x-apple.systempreferences"] {
                if name == "x-apple.systempreferences" && file.path == "HCAppCore/Permissions.swift" {
                    continue
                }
                #expect(!file.code.contains(name), "\(file.path) names \(name)")
            }
        }
    }

    @Test func theOnlyAskIsTheExistingMicrophoneRequest() throws {
        let file = try #require(
            try AppSources.files(in: ["HCMenuBar"]).first { $0.path == Self.permissionsFile })
        #expect(file.code.components(separatedBy: "mic.request").count - 1 == 1)
        #expect(file.code.contains("func askMicrophone(done: @escaping () -> Void) {\n        mic.request {"))
        // the mic request stays MicAccess's one (G-V3)
        #expect(!file.code.contains("requestRecordPermission"))
        #expect(!file.code.contains("AVCaptureDevice") && !file.code.contains("requestAccess"))
    }

    @Test func onlyTheOnboardingWiringAsksOrOpensSettings() throws {
        for file in try AppSources.files(in: AppGuardrailTests.appTargets) {
            let asks = file.code.contains("askMicrophone(") || file.code.contains(".openSettings(")
            if asks {
                #expect(
                    [Self.wiringFile, Self.permissionsFile, "HCAppCore/OnboardingModel.swift"].contains(
                        file.path), "\(file.path)")
            }
        }
        // the real permissions object is built in the onboarding wiring only
        for file in try AppSources.files(in: AppGuardrailTests.appTargets)
        where file.code.contains("SystemPermissions(") {
            #expect(file.path == Self.wiringFile, "\(file.path) builds SystemPermissions")
        }
        let wiring = try #require(
            try AppSources.files(in: ["HCMenuBar"]).first { $0.path == Self.wiringFile })
        // performed only for the model's effects (case .ask / case .openSettings), and the poll only refreshes
        #expect(wiring.code.contains("case .ask:  // the model asks only for the microphone"))
        #expect(
            wiring.code.contains("case .openSettings(let permission): permissions.openSettings(permission)"))
        #expect(wiring.code.contains("MainActor.assumeIsolated { self?.model.refresh() }"))
    }

    @Test func nothingAsksAtLaunch() throws {
        let delegate = try #require(
            try AppSources.files(in: ["HCMenuBar"]).first { $0.path == "HCMenuBar/AppDelegate.swift" })
        #expect(delegate.code.contains("onboarding.startIfNeeded()"))
        for name in Self.prompts + ["permissionClicked", "askMicrophone("] {
            #expect(!delegate.code.contains(name), "AppDelegate names \(name)")
        }
    }
}
