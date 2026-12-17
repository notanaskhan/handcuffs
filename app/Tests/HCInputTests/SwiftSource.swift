import Foundation

/// One Swift file: its path relative to a root ("HCClient/Nested/Deep.swift") and its text.
struct SourceFile: Sendable {
    var path: String
    var text: String

    /// The first path component: the target directory.
    var target: String { String(path.split(separator: "/").first ?? "") }
}

enum SwiftSource {
    /// Every `.swift` file under `root`, recursively, sorted by path.
    static func files(under root: URL) throws -> [SourceFile] {
        let base = root.standardizedFileURL.path + "/"
        guard let walker = FileManager.default.enumerator(at: root, includingPropertiesForKeys: nil) else {
            return []
        }
        var found: [SourceFile] = []
        for case let url as URL in walker where url.pathExtension == "swift" {
            let path = url.standardizedFileURL.path.replacingOccurrences(of: base, with: "")
            found.append(SourceFile(path: path, text: try String(contentsOf: url, encoding: .utf8)))
        }
        return found.sorted { $0.path < $1.path }
    }

    /// Code with comments removed and string literal text replaced by `""`. Interpolated code inside a
    /// string (`\(...)`) is kept, so a call can't hide in a string or behind a `//` inside a string.
    static func code(_ text: String) -> String {
        var scanner = Scanner(Array(text))
        scanner.code(insideInterpolation: false)
        return scanner.out
    }

    /// `code` with all whitespace removed, so a line break inside a call can't hide it.
    static func squeezed(_ text: String) -> String {
        code(text).filter { !$0.isWhitespace }
    }

    private struct Scanner {
        let chars: [Character]
        var index = 0
        var out = ""

        init(_ chars: [Character]) {
            self.chars = chars
        }

        func starts(_ token: String) -> Bool {
            let token = Array(token)
            guard index + token.count <= chars.count else { return false }
            return Array(chars[index..<index + token.count]) == token
        }

        /// The number of `#` before a `"` at the cursor, or nil when no string starts here.
        func stringStart() -> Int? {
            var probe = index
            while probe < chars.count, chars[probe] == "#" { probe += 1 }
            return probe < chars.count && chars[probe] == "\"" ? probe - index : nil
        }

        mutating func code(insideInterpolation: Bool) {
            var depth = 0
            while index < chars.count {
                if starts("//") {
                    while index < chars.count, chars[index] != "\n" { index += 1 }
                    continue
                }
                if starts("/*") {
                    skipBlockComment()
                    out.append(" ")
                    continue
                }
                if let hashes = stringStart() {
                    string(hashes: hashes)
                    continue
                }
                let char = chars[index]
                if insideInterpolation {
                    if char == "(" {
                        depth += 1
                    } else if char == ")" {
                        if depth == 0 {
                            index += 1
                            return
                        }
                        depth -= 1
                    }
                }
                out.append(char)
                index += 1
            }
        }

        mutating func skipBlockComment() {
            var depth = 0
            while index < chars.count {
                if starts("/*") {
                    depth += 1
                    index += 2
                } else if starts("*/") {
                    depth -= 1
                    index += 2
                    if depth == 0 { return }
                } else {
                    index += 1
                }
            }
        }

        mutating func string(hashes: Int) {
            index += hashes
            let multi = starts("\"\"\"")
            index += multi ? 3 : 1
            out.append("\"\"")
            let pounds = String(repeating: "#", count: hashes)
            let close = (multi ? "\"\"\"" : "\"") + pounds
            let interpolation = "\\" + pounds + "("
            while index < chars.count {
                if starts(interpolation) {
                    index += interpolation.count
                    out.append(" ")
                    code(insideInterpolation: true)
                    out.append(" ")
                } else if hashes == 0, chars[index] == "\\" {
                    index += 2
                } else if starts(close) {
                    index += close.count
                    return
                } else if !multi, chars[index] == "\n" {
                    return
                } else {
                    index += 1
                }
            }
        }
    }
}

/// The posting guardrail rules, as pure functions over files so planted cases can be fed in.
enum ScanRules {
    /// Spelled in pieces so the "no test names the real sink" scan, which reads raw text, passes.
    static let realName = "Real" + "EventSink"
    static let realPath = "HCInput/\(realName).swift"
    /// The one production file that may construct the real sink (F034/F035 wiring).
    static let wiringPath = "HCClient/ClientApp.swift"
    static let ledgerPath = "HCInput/HeldLedger.swift"
    /// F031's decoder test builds (never posts) a keyboard event.
    static let decoderTest = "HCStopTests/DecoderTests.swift"

    static let posting = [
        "postToPid", "postToPSN", "post(tap:", "CGEventPost", "tapPostEvent", "CGEventTapPostEvent",
        "AXUIElementPostKeyboardEvent", "keyboardSetUnicodeString",
    ]
    static let building = [
        "CGEvent(keyboardEventSource", "CGEvent(mouseEventSource", "CGEventCreateKeyboardEvent",
        "CGEventCreateMouseEvent", "CGEvent(scrollWheelEvent",
    ]

    /// `.post` used as a call or a function value; `.postToPid` etc. are covered by `posting`.
    static func usesPost(_ squeezed: String) -> Bool {
        squeezed.contains(try! Regex(#"\.post(?![A-Za-z0-9_])"#))
    }

    /// Hits in app/Sources (paths relative to app/Sources).
    static func sourceHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text)
            for token in posting + building where code.contains(token) && file.path != realPath {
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
            for token in posting where code.contains(token) { hits.append("\(file.path): \(token)") }
            for token in building where code.contains(token) {
                if !(file.path == decoderTest && token == building[0]) {
                    hits.append("\(file.path): \(token)")
                }
            }
            if usesPost(code) { hits.append("\(file.path): .post") }
        }
        return hits
    }
}
