import Foundation

/// One Swift file: its path relative to a root ("HCClient/Nested/Deep.swift") and its text.
struct SourceFile: Sendable {
    var path: String
    var text: String

    /// The first path component: the target directory.
    var target: String { String(path.split(separator: "/").first ?? "") }
}

/// A small Swift lexer for the guardrail scans: it knows comments (line and nested block), string
/// literals (plain, multi-line, raw, with interpolation) and regex literals (`/…/` and `#/…/#`), so a
/// quote or `//` inside one of them can't hide code from a scan.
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

    /// Code with comments removed. With `keepStrings` false, string and regex literal text is removed
    /// too (interpolated code is kept); with it true, literals are kept verbatim.
    static func code(_ text: String, keepStrings: Bool = false) -> String {
        var scanner = Scanner(Array(text), keepStrings: keepStrings)
        scanner.code(insideInterpolation: false)
        return scanner.out
    }

    /// `code` with all whitespace removed, so a line break inside a call can't hide it.
    static func squeezed(_ text: String, keepStrings: Bool = false) -> String {
        code(text, keepStrings: keepStrings).filter { !$0.isWhitespace }
    }

    private struct Scanner {
        let chars: [Character]
        let keepStrings: Bool
        var index = 0
        var out = ""

        /// A `/` after one of these (or at the start) begins a regex literal, not a division.
        private static let regexAfter: Set<Character> = [
            "(", ",", "=", ":", "[", "{", ";", "!", "&", "|", "?", "\n", "+", "-", "*", "<", ">", "^", "~",
            "%",
        ]

        init(_ chars: [Character], keepStrings: Bool) {
            self.chars = chars
            self.keepStrings = keepStrings
        }

        func starts(_ token: String, at position: Int? = nil) -> Bool {
            let start = position ?? index
            let token = Array(token)
            guard start + token.count <= chars.count else { return false }
            return Array(chars[start..<start + token.count]) == token
        }

        /// The number of `#` before `mark` at the cursor, or nil when `mark` doesn't follow them.
        func hashes(before mark: Character) -> Int? {
            var probe = index
            while probe < chars.count, chars[probe] == "#" { probe += 1 }
            return probe < chars.count && chars[probe] == mark ? probe - index : nil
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
                if let count = hashes(before: "\"") {
                    literal { $0.string(hashes: count) }
                    continue
                }
                if let count = hashes(before: "/"), count > 0 || startsBareRegex() {
                    literal { $0.regex(hashes: count) }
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

        /// Runs a literal skipper; keeps the literal verbatim, or replaces its text with a placeholder
        /// while keeping any interpolated code the skipper emitted.
        mutating func literal(_ skip: (inout Scanner) -> Void) {
            let start = index
            let mark = out.count
            if !keepStrings { out.append("\"\"") }
            skip(&self)
            if keepStrings {
                out = String(out.prefix(mark)) + String(chars[start..<index])
            }
        }

        /// `/x/` is a regex when the `/` follows an operator or opener and is not followed by space
        /// or `=`, and the line has a closing `/`; otherwise it's division.
        func startsBareRegex() -> Bool {
            guard index + 1 < chars.count, !chars[index + 1].isWhitespace, chars[index + 1] != "=" else {
                return false
            }
            var back = index - 1
            while back >= 0, chars[back] == " " || chars[back] == "\t" { back -= 1 }
            guard back < 0 || Self.regexAfter.contains(chars[back]) else { return false }
            var probe = index + 1
            while probe < chars.count, chars[probe] != "\n" {
                if chars[probe] == "\\" {
                    probe += 2
                    continue
                }
                if chars[probe] == "/" { return true }
                probe += 1
            }
            return false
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

        /// Skips `/…/` or `#/…/#` (which may span lines). Regex text is never code.
        mutating func regex(hashes: Int) {
            index += hashes + 1
            let close = "/" + String(repeating: "#", count: hashes)
            while index < chars.count {
                if chars[index] == "\\" {
                    index += 2
                } else if starts(close) {
                    index += close.count
                    return
                } else if hashes == 0, chars[index] == "\n" {
                    return
                } else {
                    index += 1
                }
            }
        }

        mutating func string(hashes: Int) {
            index += hashes
            let multi = starts("\"\"\"")
            index += multi ? 3 : 1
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
