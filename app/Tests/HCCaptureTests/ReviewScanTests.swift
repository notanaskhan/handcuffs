import Foundation
import Testing

/// Security review LOW 2 (runtime-name side doors) and LOW 3 (backend used only through the service;
/// real listings preflight first).
extension HCCaptureTests {
    private static func hits(_ text: String, path: String = "HCClient/A.swift") -> [String] {
        CaptureScan.sourceHits([SourceFile(path: path, text: text)])
    }

    @Test func plantedRuntimeNameLookupsInSourcesAreCaught() {
        let planted = [
            ("let c: AnyClass? = NSClassFromString(n)", "NSClassFromString"),
            ("let s = NSSelectorFromString(n)", "NSSelectorFromString"),
            ("let f = CFBundleGetFunctionPointerForName(b, n)", "CFBundleGetFunctionPointerForName"),
            ("let k = objc_getClass(n)", "objc_getClass"),
            ("objc_msgSend(o, s)", "objc_msgSend"),
            ("let p = Process()", "Process("),
            ("posix_spawn(&pid, path, nil, nil, argv, nil)", "posix_spawn"),
            ("let b = Bundle(path: p)", "Bundle(path:"),
            ("_ = b?.load()", ".load()"),
            ("CFBundleLoadExecutable(b)", "CFBundleLoadExecutable"),
        ]
        for (text, token) in planted {
            #expect(Self.hits(text) == ["HCClient/A.swift: \(token)"], "\(text)")
            #expect(Self.hits(text, path: CaptureScan.realPath).contains("\(CaptureScan.realPath): \(token)"))
        }
        #expect(Set(planted.map(\.1)) == Set(CaptureScan.runtimeNames))
        // Evaluator's surviving mutant: a split-string class lookup in HCClient.
        #expect(
            Self.hits("let c: AnyClass? = NSClassFromString(\"SCShare\" + \"ableContent\")")
                == ["HCClient/A.swift: NSClassFromString"])
        // Loading a bundle by path, then its code.
        #expect(
            Self.hits("let b = Bundle(path: \"/x.bundle\"); _ = b?.load()") == [
                "HCClient/A.swift: Bundle(path:", "HCClient/A.swift: .load()",
            ])
        #expect(Self.hits("let h = dlopen(p, 0)") == ["HCClient/A.swift: dlopen"])
        // Comments are not code, and ProcessInfo is not Process(.
        #expect(Self.hits("// Process()").isEmpty)
        #expect(Self.hits("let p = ProcessInfo.processInfo").isEmpty)
    }

    @Test func plantedDirectBackendUseOutsideCaptureCodeIsCaught() {
        for text in [
            "let w = try await backend.windows()", "let a = try await b.windowsAbove(windowID: 1)",
            "let s = try b.pointPixelScale(windowID: 1)",
            "let i = try await b.capture(windowID: 1, pixelWidth: 2, pixelHeight: 3)",
            "let g = b.screenRecordingGranted()", "struct X: CaptureBackend {}",
            "extension Y: HCCapture.CaptureBackend {}",
        ] {
            #expect(!Self.hits(text).isEmpty, "\(text)")
            #expect(Self.hits(text, path: CaptureScan.toolMain).isEmpty, "\(text)")
            #expect(Self.hits(text, path: "HCCapture/CaptureService.swift").isEmpty, "\(text)")
            #expect(Self.hits(text, path: "HCCaptureTestSupport/FakeCaptureBackend.swift").isEmpty, "\(text)")
        }
        // The service is the production entry point; other `windows(pid:)` seams are unaffected.
        #expect(Self.hits("let o = await service.capture(request)").isEmpty)
        #expect(Self.hits("let w = workspace.windows(pid: pid)").isEmpty)
    }

    @Test func realBackendListingsPreflightFirst() throws {
        let real = try #require(
            try SwiftSource.files(under: CapturePaths.allSources).first { $0.path == CaptureScan.realPath })
        let code = SwiftSource.squeezed(real.text)
        let guardCall = "guardCGPreflightScreenCaptureAccess()else{throw.permissionDenied}"
        for name in ["funcwindows()", "funcwindowsAbove("] {
            let start = try #require(code.range(of: name), "\(name)")
            let body = code[start.upperBound...]
            let preflight = try #require(body.range(of: guardCall), "\(name)")
            let listing = try #require(body.range(of: "SCShareableContent.excludingDesktopWindows("))
            #expect(preflight.lowerBound < listing.lowerBound, "\(name)")
        }
    }
}
