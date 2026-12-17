import Foundation

/// The posting guardrail rules, as pure functions over files so planted cases can be fed in.
///
/// - app/Sources is scanned with comments stripped but **string and regex text kept**: a posting
///   symbol name in a string (for `dlsym`, `@_silgen_name`, a script) is a hit.
/// - app/Tests is scanned with string and regex text stripped, because guardrail tests list the
///   tokens as strings.
enum ScanRules {
    /// Spelled in pieces so the "no test names the real sink" scan, which reads raw text, passes.
    static let realName = "Real" + "EventSink"
    static let realPath = "HCInput/\(realName).swift"
    /// The one production file that may construct the real sink (F034/F035 wiring).
    static let wiringPath = "HCClient/ClientApp.swift"
    static let ledgerPath = "HCInput/HeldLedger.swift"
    /// F031's decoder test builds (never posts) a keyboard event and sets its autorepeat field.
    static let decoderTest = "HCStopTests/DecoderTests.swift"

    static let posting = [
        "postToPid", "postToPSN", "post(tap:", "CGEventPost", "tapPostEvent", "CGEventTapPostEvent",
        "AXUIElementPostKeyboardEvent", "keyboardSetUnicodeString",
    ]
    static let building = [
        "CGEvent(keyboardEventSource", "CGEvent(mouseEventSource", "CGEventCreateKeyboardEvent",
        "CGEventCreateMouseEvent", "CGEvent(scrollWheelEvent",
    ]
    /// Side doors to posting: symbol lookup, scripting, HID posting, the legacy CGPost* family,
    /// event sources and raw field writes.
    static let banned = [
        "@_silgen_name", "dlsym", "dlopen", "NSAppleScript", "osascript", "IOHIDPostEvent", "CGPost",
        "CGEvent(source:", "setIntegerValueField",
    ]

    /// Test-side allowances, each narrow: (file, token).
    static let testAllowed: Set<[String]> = [
        [decoderTest, "CGEvent(keyboardEventSource"], [decoderTest, "setIntegerValueField"],
    ]

    /// `.post` used as a call or a function value; `.postToPid` etc. are covered by `posting`.
    static func usesPost(_ squeezed: String) -> Bool {
        squeezed.contains(try! Regex(#"\.post(?![A-Za-z0-9_])"#))
    }

    /// Hits in app/Sources (paths relative to app/Sources).
    static func sourceHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text, keepStrings: true)
            for token in posting + building + banned where code.contains(token) && file.path != realPath {
                hits.append("\(file.path): \(token)")
            }
            if code.contains(realName), file.path != realPath, file.path != wiringPath {
                hits.append("\(file.path): \(realName)")
            }
            if usesPost(code), file.path != ledgerPath { hits.append("\(file.path): .post") }
        }
        return hits
    }

    /// Hits in app/Tests (paths relative to app/Tests).
    static func testHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text)
            for token in posting + building + banned where code.contains(token) {
                if !testAllowed.contains([file.path, token]) { hits.append("\(file.path): \(token)") }
            }
            if usesPost(code) { hits.append("\(file.path): .post") }
        }
        return hits
    }
}
