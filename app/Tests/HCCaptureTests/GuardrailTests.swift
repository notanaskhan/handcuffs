import Foundation
import Testing

/// Static checks: only HCCapture's real backend references ScreenCaptureKit; no titles, no logging,
/// imports, packaging (contract "Static checks", Rev 2 item 6).
extension HCCaptureTests {
    private static var sourceFiles: [SourceFile] {
        get throws { try SwiftSource.files(under: CapturePaths.allSources) }
    }

    private static func source(_ path: String) throws -> SourceFile {
        try #require(try sourceFiles.first { $0.path == path }, "\(path)")
    }

    @Test func screenCaptureKitLivesOnlyInTheRealBackend() throws {
        let sources = try Self.sourceFiles
        #expect(sources.contains { $0.path == CaptureScan.realPath })
        #expect(sources.contains { $0.path == CaptureScan.toolMain })
        let sourceHits = CaptureScan.sourceHits(sources)
        let testHits = CaptureScan.testHits(try SwiftSource.files(under: CapturePaths.allTests))
        #expect(sourceHits.isEmpty, "\(sourceHits)")
        #expect(testHits.isEmpty, "\(testHits)")
    }

    @Test func realBackendUsesTheContractedCallsOnly() throws {
        let real = try Self.source(CaptureScan.realPath)
        let code = SwiftSource.squeezed(real.text, keepStrings: true)
        for token in [
            "CGPreflightScreenCaptureAccess()", "desktopIndependentWindow:", "captureImage(contentFilter:",
            "showsCursor=false", "excludingDesktopWindows(", "userDeclined", "ignoreShadowsSingleWindow=true",
            "scalesToFit=true", "onScreenWindowsOnlyAbove:",
            // vision-core: full-display capture with every excluded app (and this process) left out
            "SCContentFilter(display:display,excludingApplications:apps,exceptingWindows:[])",
        ] {
            #expect(code.contains(token), "\(token)")
        }
        #expect(
            CaptureScan.imports(real) == [
                "import CoreGraphics", "import Foundation", "import ScreenCaptureKit",
            ])
    }

    @Test func otherCaptureFilesImportOSFrameworksOnlyAndHoldNoFakes() throws {
        let allowed: Set<String> = [
            "import CoreGraphics", "import Foundation", "import ImageIO", "import UniformTypeIdentifiers",
        ]
        let files = try Self.sourceFiles.filter {
            $0.target == "HCCapture" && $0.path != CaptureScan.realPath
        }
        #expect(files.count >= 7)
        for file in files {
            #expect(Set(CaptureScan.imports(file)).isSubset(of: allowed), "\(file.path)")
            #expect(!SwiftSource.code(file.text).contains("Fake"), "\(file.path)")
        }
    }

    @Test func toolImportsOnlyHCCaptureAndOSFrameworks() throws {
        let allowed: Set<String> = [
            "import AppKit", "import CoreGraphics", "import Darwin", "import Foundation", "import HCCapture",
            "import ImageIO",
        ]
        for file in try Self.sourceFiles where file.target == "hc-capture-check" {
            #expect(Set(CaptureScan.imports(file)).isSubset(of: allowed), "\(file.path)")
        }
        let main = try Self.source(CaptureScan.toolMain)
        #expect(main.text.contains("\"dev.hcfixture.FixtureApp\""))
    }

    @Test func packageAddsCaptureTargetsWithoutTouchingOthers() throws {
        let manifest = try String(
            contentsOf: CapturePaths.app.appendingPathComponent("Package.swift"), encoding: .utf8)
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(lines.filter { $0.contains("name: \"HCCapture\"") } == [".target(name: \"HCCapture\"),"])
        #expect(
            lines.filter { $0.contains("name: \"hc-capture-check\"") } == [
                ".executableTarget(name: \"hc-capture-check\", dependencies: [\"HCCapture\"]),"
            ])
        let support = lines.filter { $0.contains("HCCaptureTestSupport") }
        #expect(support.count == 2)
        for line in support where !line.hasPrefix(".target(name: \"HCCaptureTestSupport\"") {
            #expect(line.hasPrefix(".testTarget("), "\(line)")
        }
        for file in try Self.sourceFiles where file.target != "HCCaptureTestSupport" {
            #expect(!file.text.contains("HCCaptureTestSupport"), "\(file.path)")
        }
        // vision-core (ADR 0073): HCClient depends on HCCapture for full-display capture (CuWiring only).
    }

    @Test func noTestOrTestSupportFileNamesTheRealBackend() throws {
        let support = try Self.sourceFiles.filter { $0.target == "HCCaptureTestSupport" }
        #expect(support.count == 3)
        for file in support { #expect(!file.text.contains(CaptureScan.realName), "\(file.path)") }
    }

    @Test func lexerIsSharedNotCopied() throws {
        let link = CapturePaths.tests.appendingPathComponent("SwiftSource.swift").path
        let target = try FileManager.default.destinationOfSymbolicLink(atPath: link)
        #expect(target == "../HCInputTests/SwiftSource.swift")
    }
}
