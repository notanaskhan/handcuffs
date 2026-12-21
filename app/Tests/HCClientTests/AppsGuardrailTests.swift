import Foundation
import Testing

/// F191 guardrails (step 2, Rev 1 R2/R9, D17), source scans of the squeezed files: the launch signature rule
/// is unchanged and the same for every root; `trustedURL` delegates to the pure `trustedPath` with the passwd
/// home; `UserHome` never reads the environment; the observe handler never reaches into the apps handler and
/// nothing blocks on the apps queue; the check tool is never bundled.
extension ActGuardrailTests {
    static func squeezedSource(_ path: String) throws -> String {
        let file = try #require(try SwiftSource.files(under: Self.sources).first { $0.path == path })
        return SwiftSource.squeezed(file.text, keepStrings: true)
    }

    @Test func signatureRequirementUnchanged() throws {
        let trust = try Self.squeezedSource("HCClient/LaunchTrust.swift")
        #expect(trust.contains(#"identifier\"\(bundleID)\"andanchorapplegeneric"#))
        #expect(trust.contains("kSecCSBasicValidateOnly"))
        // One signature check for every root: no root name anywhere near the `signed(` call.
        let code = try SwiftSource.squeezed(
            #require(
                try SwiftSource.files(under: Self.sources).first { $0.path == "HCClient/LaunchTrust.swift" }
            ).text)
        for call in code.components(separatedBy: "signed(").dropFirst() {
            #expect(!call.prefix(120).contains("Applications"))
        }
    }

    @Test func trustedURLDelegatesToTrustedPath() throws {
        let trust = try Self.squeezedSource("HCClient/LaunchTrust.swift")
        let body = try #require(trust.components(separatedBy: "staticfunctrustedURL(").dropFirst().first)
        let inside = body.components(separatedBy: "staticfunc").first ?? body
        #expect(inside.contains("trustedPath(unresolved:"))
        #expect(inside.contains("home:UserHome.current()"))
        #expect(!inside.contains("allowedLocation("))
    }

    @Test func userHomeComesFromThePasswordDatabase() throws {
        let home = try Self.squeezedSource("HCClient/UserHome.swift")
        #expect(home.contains("getpwuid(getuid())"))
        for banned in [
            "HOME", "ProcessInfo", "environment", "NSHomeDirectory", "homeDirectoryForCurrentUser",
        ] {
            #expect(!home.contains(banned), "UserHome.swift names \(banned)")
        }
    }

    @Test func observeNeverReachesTheAppsHandler() throws {
        let observe = try Self.squeezedSource("HCClient/ObserveService.swift")
        #expect(!observe.contains("AppsService"))
        let files = try SwiftSource.files(under: Self.sources)
        for file in files {
            let code = SwiftSource.squeezed(file.text)
            #expect(!code.contains("apps.queue.sync") && !code.contains("appsQueue.sync"), "\(file.path)")
        }
        let apps = try Self.squeezedSource("HCClient/AppsService.swift")
        #expect(apps.contains("latch.appsLatch(privateApp:") && apps.contains("latch.latchState()"))
    }

    @Test func theAppsCheckToolIsNeverBundled() throws {
        for script in ["make-menubar-app.sh", "make-fixture-app.sh", "make-electron-like-app.sh"] {
            let text = try String(
                contentsOf: ClientPaths.app.appendingPathComponent("Support/\(script)"), encoding: .utf8)
            #expect(!text.contains("hc-apps-check"), "\(script)")
        }
        let tool = try Self.squeezedSource("hc-apps-check/main.swift")
        for banned in [
            "openApplication(", ".activate(", "LaunchTrust.open(", "AXUIElement", "write(to:", "FileHandle(",
        ] {
            #expect(!tool.contains(banned), "hc-apps-check uses \(banned)")
        }
    }
}
