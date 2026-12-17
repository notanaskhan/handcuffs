import Foundation

/// The capture guardrail rules (contract "Static checks" and Rev 2 item 6), as pure functions over files
/// so planted bypasses can be fed in. Uses the shared `SwiftSource` lexer (a symlink to HCInputTests').
///
/// - app/Sources: comments stripped, **string text kept** (a symbol name in a string is a hit).
/// - app/Tests: comments and string text stripped, because guardrail tests list tokens as strings.
enum CaptureScan {
    /// Spelled in pieces so the raw-text "no test names the real backend" check passes on this file.
    static let realName = "Real" + "CaptureBackend"
    static let realPath = "HCCapture/\(realName).swift"
    static let toolMain = "hc-capture-check/main.swift"
    /// The future production wiring file (F075/F077) may construct the real backend.
    static let wiringPath = "HCClient/ClientApp.swift"

    /// ScreenCaptureKit and the Screen Recording preflight: only the real backend may name them.
    static let screenCaptureKit = [
        "ScreenCaptureKit", "SCShareableContent", "SCContentFilter", "SCScreenshot", "SCStream", "SCWindow",
        "SCRunningApplication", "SCDisplay", "CGPreflightScreenCaptureAccess",
    ]
    /// Never anywhere, the real backend included: prompting, other capture paths, other SCK modes,
    /// symbol lookup.
    static let banned = [
        "CGRequestScreenCaptureAccess", "CGWindowListCreateImage", "CGDisplayCreateImage", "CGDisplayStream",
        "AVCaptureScreenInput", "screencapture", "SCContentSharingPicker", "captureScreenshot(",
        "captureSampleBuffer", "SCStreamOutput", "init(display:", "SCContentFilter(display:", "dlsym",
        "dlopen",
        "@_silgen_name",
    ]
    /// Window titles are never read by capture code (Rev 2 item 6).
    static let titles = [".title", "kCGWindowName", "CGWindowListCopyWindowInfo", "windowTitle"]
    /// HCCapture never logs or writes files (S-14).
    static let logging = ["print(", "fputs", "NSLog", "os_log", "Logger(", "write(to:", "FileManager"]

    static func isCaptureCode(_ path: String) -> Bool {
        path.hasPrefix("HCCapture/") || path.hasPrefix("hc-capture-check/")
    }

    /// Hits in app/Sources (paths relative to app/Sources).
    static func sourceHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text, keepStrings: true)
            func hit(_ tokens: [String]) {
                for token in tokens where code.contains(token) { hits.append("\(file.path): \(token)") }
            }
            if file.path != realPath { hit(screenCaptureKit) }
            hit(banned)
            if isCaptureCode(file.path) { hit(titles) }
            if file.path.hasPrefix("HCCapture/") { hit(logging) }
            if code.contains(realName), ![realPath, toolMain, wiringPath].contains(file.path) {
                hits.append("\(file.path): \(realName)")
            }
        }
        return hits
    }

    /// Hits in app/Tests (paths relative to app/Tests). Test support lives in Sources and is scanned there.
    static func testHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text)
            for token in screenCaptureKit + banned where code.contains(token) {
                hits.append("\(file.path): \(token)")
            }
            if file.text.contains(realName) { hits.append("\(file.path): \(realName)") }
        }
        return hits
    }

    /// The `import` lines of a file (comments stripped).
    static func imports(_ file: SourceFile) -> [String] {
        SwiftSource.code(file.text).split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { $0.hasPrefix("import ") || $0.contains("@_exported") || $0.contains("@testable") }
    }
}
