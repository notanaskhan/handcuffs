import Foundation
import Testing

/// Onboarding: the app reads macOS permissions in one file, asks only from a click, and opens System Settings
/// only from a click. Reads (preflight) never prompt; the requests sit inside `ask`, which only the onboarding
/// wiring calls, for the model's `.ask` effect (returned only by `permissionClicked`).
@Suite struct OnboardingGuardrailTests {
    static let permissionsFile = "HCMenuBar/SystemPermissions.swift"
    static let wiringFile = "HCMenuBar/OnboardingWiring.swift"
    static let reads = [
        "AXIsProcessTrusted()", "CGPreflightListenEventAccess", "CGPreflightScreenCaptureAccess",
    ]
    static let requests = [
        "AXIsProcessTrustedWithOptions", "CGRequestListenEventAccess", "CGRequestScreenCaptureAccess",
    ]

    /// The names TaskBarGuardrailTests' G-T4 list bans everywhere else.
    static func allows(_ name: String, in path: String) -> Bool {
        path == permissionsFile && (reads + requests).contains(name)
    }

    @Test func permissionAPIsLiveInOneFile() throws {
        for file in try AppSources.files(in: AppGuardrailTests.appTargets)
        where file.path != Self.permissionsFile {
            for name in Self.reads + Self.requests + ["AXIsProcessTrusted", "x-apple.systempreferences"] {
                if name == "x-apple.systempreferences" && file.path == "HCAppCore/Permissions.swift" {
                    continue
                }
                #expect(!file.code.contains(name), "\(file.path) names \(name)")
            }
        }
    }

    @Test func requestsAreOnlyInsideAskAndEachOnce() throws {
        let file = try #require(
            try AppSources.files(in: ["HCMenuBar"]).first { $0.path == Self.permissionsFile })
        let ask = try #require(file.code.range(of: "func ask("))
        let open = try #require(file.code.range(of: "func openSettings("))
        let body = file.code[ask.upperBound..<open.lowerBound]
        for request in Self.requests {
            #expect(file.code.components(separatedBy: request).count - 1 == 1, "\(request)")
            #expect(body.contains(request), "\(request) outside ask")
        }
        // the mic request stays MicAccess's one (G-V3)
        #expect(!file.code.contains("requestRecordPermission"))
        #expect(!file.code.contains("AVCaptureDevice") && !file.code.contains("requestAccess"))
    }

    @Test func onlyTheOnboardingWiringAsksOrOpensSettings() throws {
        for file in try AppSources.files(in: AppGuardrailTests.appTargets) {
            let asks = file.code.contains("permissions.ask(") || file.code.contains(".openSettings(")
            if asks {
                #expect(
                    [Self.wiringFile, "HCAppCore/OnboardingModel.swift"].contains(file.path), "\(file.path)")
            }
        }
        let wiring = try #require(
            try AppSources.files(in: ["HCMenuBar"]).first { $0.path == Self.wiringFile })
        // performed only for the model's effects (case .ask / case .openSettings), and the poll only refreshes
        #expect(wiring.code.contains("case .ask(let permission):"))
        #expect(
            wiring.code.contains("case .openSettings(let permission): permissions.openSettings(permission)"))
        #expect(wiring.code.contains("MainActor.assumeIsolated { self?.model.refresh() }"))
    }

    @Test func nothingAsksAtLaunch() throws {
        let delegate = try #require(
            try AppSources.files(in: ["HCMenuBar"]).first { $0.path == "HCMenuBar/AppDelegate.swift" })
        #expect(delegate.code.contains("onboarding.startIfNeeded()"))
        for name in Self.requests + ["permissionClicked", "permissions.ask("] {
            #expect(!delegate.code.contains(name), "AppDelegate names \(name)")
        }
    }
}
