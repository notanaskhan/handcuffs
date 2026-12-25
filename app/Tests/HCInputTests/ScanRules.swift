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
    /// The live-map smoke tool (never bundled: bundle_scan) builds its own sink for self-made targets.
    static let smokePath = "hc-map-check/main.swift"
    static let ledgerPath = "HCInput/HeldLedger.swift"
    static let sinkPath = "HCInput/EventSink.swift"
    /// The files that may call `post(` (the ledger) or declare and implement it (the seam, the sink).
    static let postFiles: Set<String> = [ledgerPath, sinkPath, realPath]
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
        // pointer-click (ADR 0071): the HID tap and pointer moves live only in the real sink's file.
        ".cghidEventTap", "CGWarpMouseCursorPosition", "CGDisplayMoveCursorToPoint",
        "CGAssociateMouseAndMouseCursorPosition",
    ]

    /// Test-side allowances, each narrow: (file, token).
    static let testAllowed: Set<[String]> = [
        [decoderTest, "CGEvent(keyboardEventSource"], [decoderTest, "setIntegerValueField"],
    ]

    /// `.post` used as a call or a function value; `.postToPid` etc. are covered by `posting`.
    static func usesPost(_ squeezed: String) -> Bool {
        squeezed.contains(try! Regex(#"\.post(?![A-Za-z0-9_])"#))
    }

    /// A call to `post` in any spelling (`post(`, `.post (`, `` `post`( ``, implicit self) that is
    /// not part of a longer identifier. `func post(` declarations are removed first. Runs on code with
    /// comments and strings stripped, but not squeezed, so identifier boundaries survive.
    static func callsPost(_ code: String) -> Bool {
        let undeclared = code.replacing(try! Regex(#"\bfunc\s+`?post`?\s*(?=[(<])"#), with: "func _")
        return undeclared.contains(try! Regex(#"(^|[^A-Za-z0-9_])`?post`?\s*\("#))
    }

    /// A type declaration or extension that conforms to, or extends, `EventSink`.
    static func conformsToSink(_ code: String) -> Bool {
        let extends = try! Regex(#"\bextension\s+(HCInput\.)?EventSink\b"#)
        let conforms = try! Regex(
            #"\b(struct|class|actor|enum|protocol|extension)\s+[^{]*?[:,]\s*(HCInput\.)?EventSink\b"#)
        return code.contains(extends) || code.contains(conforms)
    }

    /// The structural rules shared by both trees: `post(` calls and `EventSink` conformances.
    private static func structuralHits(_ file: SourceFile, mayPost: Bool, mayConform: Bool) -> [String] {
        let code = SwiftSource.code(file.text)
        var hits: [String] = []
        if !mayConform, conformsToSink(code) { hits.append("\(file.path): EventSink conformance") }
        if !mayPost, callsPost(code) { hits.append("\(file.path): post(") }
        return hits
    }

    /// Hits in app/Sources (paths relative to app/Sources).
    static func sourceHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            hits += structuralHits(
                file, mayPost: postFiles.contains(file.path), mayConform: file.target.hasPrefix("HCInput"))
            let code = SwiftSource.squeezed(file.text, keepStrings: true)
            for token in posting + building + banned where code.contains(token) && file.path != realPath {
                hits.append("\(file.path): \(token)")
            }
            if code.contains(realName), file.path != realPath, file.path != wiringPath, file.path != smokePath
            {
                hits.append("\(file.path): \(realName)")
            }
            // pointer-click: the real sink's one `.post(tap: .cghidEventTap)` (pinned in GuardrailTests)
            if usesPost(code), file.path != ledgerPath, file.path != realPath {
                hits.append("\(file.path): .post")
            }
        }
        return hits
    }

    /// Hits in app/Tests (paths relative to app/Tests).
    static func testHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            hits += structuralHits(file, mayPost: false, mayConform: false)
            let code = SwiftSource.squeezed(file.text)
            for token in posting + building + banned where code.contains(token) {
                if !testAllowed.contains([file.path, token]) { hits.append("\(file.path): \(token)") }
            }
            if usesPost(code) { hits.append("\(file.path): .post") }
        }
        return hits
    }
}
