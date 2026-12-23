import Foundation
import Testing

/// Planted bypasses the capture guardrail must catch (contract "Planted guardrail cases", Rev 2 item 6).
extension HCCaptureTests {
    private static func sourceHits(_ text: String, path: String = "HCClient/A.swift") -> [String] {
        CaptureScan.sourceHits([SourceFile(path: path, text: text)])
    }

    @Test func plantedShareableContentOutsideTheRealBackendIsCaught() {
        #expect(
            Self.sourceHits("let c = try await SCShareableContent.current")
                == ["HCClient/A.swift: SCShareableContent"])
        #expect(
            Self.sourceHits("let c = SCShareableContent.current", path: "HCClient/Nested/Deep/B.swift")
                == ["HCClient/Nested/Deep/B.swift: SCShareableContent"])
        #expect(Self.sourceHits("let c = SCShareableContent.current", path: CaptureScan.realPath).isEmpty)
    }

    @Test func plantedPromptInsideTheRealBackendIsCaught() {
        #expect(
            Self.sourceHits("_ = CGRequestScreenCaptureAccess()", path: CaptureScan.realPath) == [
                "\(CaptureScan.realPath): CGRequestScreenCaptureAccess"
            ])
    }

    @Test func plantedSymbolNameInAStringInSourcesIsCaught() {
        #expect(
            Self.sourceHits("let name = \"SCScreenshotManager\"") == ["HCClient/A.swift: SCScreenshot"])
        // Comments are not code.
        #expect(Self.sourceHits("/* SCWindow */ let x = 1").isEmpty)
        #expect(Self.sourceHits("// SCWindow").isEmpty)
    }

    @Test func plantedDisplayFilterInTheRealBackendIsCaught() {
        let hits = Self.sourceHits(
            "let f = SCContentFilter(display: d, excludingWindows: [])", path: CaptureScan.realPath)
        // vision-core: a display filter may only exclude apps
        #expect(hits.contains("\(CaptureScan.realPath): excludingWindows:"))
    }

    @Test func plantedLoggingInHCCaptureIsCaught() {
        #expect(
            Self.sourceHits("print(jpeg.count)", path: "HCCapture/FrameEncoder.swift") == [
                "HCCapture/FrameEncoder.swift: print("
            ])
        // Logging is allowed outside HCCapture (the tool prints numbers).
        #expect(Self.sourceHits("print(1)", path: CaptureScan.toolMain).isEmpty)
    }

    @Test func plantedTitleReadsAreCaught() {
        #expect(
            Self.sourceHits("let t = window.title", path: CaptureScan.realPath) == [
                "\(CaptureScan.realPath): .title"
            ])
        #expect(
            Self.sourceHits("let k = kCGWindowName", path: CaptureScan.toolMain) == [
                "\(CaptureScan.toolMain): kCGWindowName"
            ])
        #expect(
            Self.sourceHits("let l = CGWindowListCopyWindowInfo(o, 0)", path: "hc-capture-check/Other.swift")
                == [
                    "hc-capture-check/Other.swift: CGWindowListCopyWindowInfo"
                ])
        // Titles are only banned in capture code.
        #expect(Self.sourceHits("let t = w.title", path: "FixtureApp/A.swift").isEmpty)
    }

    @Test func plantedRealBackendOutsideItsFilesIsCaught() {
        let text = "let b = \(CaptureScan.realName)()"
        #expect(Self.sourceHits(text) == ["HCClient/A.swift: \(CaptureScan.realName)"])
        #expect(Self.sourceHits(text, path: CaptureScan.toolMain).isEmpty)
        #expect(Self.sourceHits(text, path: CaptureScan.wiringPath).isEmpty)
        #expect(
            CaptureScan.testHits([SourceFile(path: "HCCaptureTests/X.swift", text: text)]) == [
                "HCCaptureTests/X.swift: \(CaptureScan.realName)"
            ])
    }

    @Test func plantedSCKInTestCodeIsCaughtButNotInTestStrings() {
        let code = SourceFile(path: "HCClientTests/A.swift", text: "let w: SCWindow? = nil")
        #expect(CaptureScan.testHits([code]) == ["HCClientTests/A.swift: SCWindow"])
        let string = SourceFile(path: "HCClientTests/A.swift", text: "let token = \"SCWindow\"")
        #expect(CaptureScan.testHits([string]).isEmpty)
    }

    @Test func recursiveLoaderFindsNestedFiles() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(
            "hc-f074-\(UUID().uuidString)")
        let deep = root.appendingPathComponent("HCClient/Nested/Deep")
        try FileManager.default.createDirectory(at: deep, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        try "let c = SCShareableContent.self".write(
            to: deep.appendingPathComponent("X.swift"), atomically: true, encoding: .utf8)
        let hits = CaptureScan.sourceHits(try SwiftSource.files(under: root))
        #expect(hits == ["HCClient/Nested/Deep/X.swift: SCShareableContent"])
    }
}
