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
    /// vision-core (ADR 0073): the computer-use wiring builds the real backend for full-display capture, and
    /// the screen answer (`CuScreen.swift`) reaches it through the `DisplayCaptureBackend` seam only.
    static let cuWiringPath = "HCClient/CuWiring.swift"
    static let cuScreenPath = "HCClient/CuScreen.swift"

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
        "captureSampleBuffer", "SCStreamOutput", "dlsym",
        // vision-core: a display filter only ever excludes apps (ours, password managers, hard-deny apps)
        "excludingWindows:",
        "dlopen",
        "@_silgen_name",
    ]
    /// Window titles are never read by capture code (Rev 2 item 6).
    static let titles = [".title", "kCGWindowName", "CGWindowListCopyWindowInfo", "windowTitle"]
    /// HCCapture never logs or writes files (S-14).
    static let logging = ["print(", "fputs", "NSLog", "os_log", "Logger(", "write(to:", "FileManager"]

    /// Runtime-name side doors (security review LOW 2): banned in all of app/Sources. No Sources file used
    /// any of them when this rule was added; the one allowance since is `spawnerPath` (F101).
    static let runtimeNames = [
        "NSClassFromString", "NSSelectorFromString", "CFBundleGetFunctionPointerForName", "objc_getClass",
        "objc_msgSend", "Process(", "posix_spawn",
        // Evaluator note: loading code by path at run time (dlopen is already in `banned`).
        "Bundle(path:", ".load()", "CFBundleLoadExecutable",
    ]
    /// Backend methods (security review LOW 3): production code reaches the backend only through
    /// `CaptureService.capture`. HCCapture itself, its test support and the manual tool are exempt.
    static let backendCalls = [
        ".windows()", ".windowsAbove(", ".pointPixelScale(", ".capture(windowID:", ".screenRecordingGranted(",
    ]

    /// Onboarding: the menu-bar app's permissions file may read the Screen Recording grant; nothing else.
    static let onboardingPath = "HCMenuBar/SystemPermissions.swift"
    static let preflight = "CGPreflightScreenCaptureAccess"

    /// F101 (ADR 0032): the menu-bar app's one spawner of its brain. No other file may spawn.
    static let spawnerPath = "HCAppCore/RealSpawnLauncher.swift"

    /// file-tools (ADR 0079): the one zip child, `/usr/bin/zip` at a fixed path (FileWiring.zipTool).
    static let zipPath = "HCClient/FileWiring.swift"

    static func spawnAllowed(_ path: String, _ token: String) -> Bool {
        (token == "posix_spawn" && path == spawnerPath) || (token == "Process(" && path == zipPath)
    }

    static func isCaptureCode(_ path: String) -> Bool {
        path.hasPrefix("HCCapture/") || path.hasPrefix("hc-capture-check/")
    }

    static func mayUseBackend(_ path: String) -> Bool {
        isCaptureCode(path) || path.hasPrefix("HCCaptureTestSupport/") || path == cuScreenPath
            || path == "HCClient/CuFiles.swift"  // file-tools: the screenshot action's Screen Recording check
    }

    /// `token` not preceded by an identifier character when it starts with one (so `startProcess(` and
    /// `NSProcess(` don't hit). Tokens starting with `.` match anywhere.
    static func names(_ code: String, _ token: String) -> Bool {
        let escaped = NSRegularExpression.escapedPattern(for: token)
        guard token.first.map({ $0.isLetter || $0 == "_" }) ?? false else { return code.contains(token) }
        return code.contains(try! Regex("(^|[^A-Za-z0-9_])" + escaped))
    }

    /// A type that conforms to, or extends, `CaptureBackend` (on squeezed code).
    static func conformsToBackend(_ code: String) -> Bool {
        code.contains(try! Regex(#"[:,](HCCapture\.)?CaptureBackend(?![A-Za-z0-9_])"#))
    }

    /// Hits in app/Sources (paths relative to app/Sources).
    static func sourceHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text, keepStrings: true)
            func hit(_ tokens: [String]) {
                for token in tokens where code.contains(token) { hits.append("\(file.path): \(token)") }
            }
            if file.path != realPath {
                // Onboarding's permission row reads the Screen Recording grant (preflight only, never prompts).
                hit(screenCaptureKit.filter { !(file.path == onboardingPath && $0 == preflight) })
            }
            hit(banned)
            if isCaptureCode(file.path) { hit(titles) }
            if file.path.hasPrefix("HCCapture/") { hit(logging) }
            for token in runtimeNames where names(code, token) && !spawnAllowed(file.path, token) {
                hits.append("\(file.path): \(token)")
            }
            if !mayUseBackend(file.path) {
                hit(backendCalls)
                if conformsToBackend(code) { hits.append("\(file.path): CaptureBackend conformance") }
            }
            if code.contains(realName), ![realPath, toolMain, wiringPath, cuWiringPath].contains(file.path) {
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
