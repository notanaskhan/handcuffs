import Foundation
import Testing

/// fix-ax-trust: the client reads Accessibility trust only with the non-prompting call. The prompting
/// variant (and its prompt option) would pop a system dialog, so it never appears in app/Sources (code or
/// strings, whole or assembled from `+`-joined literals) nor in app/Tests code. Tokens are spelled in pieces.
enum TrustPromptScan {
    static let banned = [
        "AXIsProcessTrusted" + "WithOptions", "AXTrustedCheck" + "OptionPrompt",
    ]

    /// Paths of `files` that use a banned token; `keepStrings` also scans string literals.
    static func violations(_ files: [SourceFile], keepStrings: Bool) -> [String] {
        files.filter { file in
            let code = SwiftSource.code(file.text, keepStrings: keepStrings)
            let joined = keepStrings ? FlagScan.joinedLiterals(file.text) : []
            return banned.contains { token in
                code.contains(token) || joined.contains { $0.contains(token) }
            }
        }.map(\.path)
    }
}

extension HCClientTests {
    @Test func thePromptingTrustCallIsNeverUsed() throws {
        let sources = try SwiftSource.files(under: Self.appSources)
        #expect(sources.count > 20)
        #expect(sources.contains { SwiftSource.code($0.text).contains("AXIsProcessTrusted()") })
        #expect(TrustPromptScan.violations(sources, keepStrings: true).isEmpty)
        let tests = try SwiftSource.files(under: Self.appTests)
        #expect(TrustPromptScan.violations(tests, keepStrings: false).isEmpty)
    }

    @Test func plantedPromptingTrustCallsAreCaught() {
        let planted = [
            "let t = \(TrustPromptScan.banned[0])(nil)",
            "let o = [k\(TrustPromptScan.banned[1]).takeUnretainedValue(): true]",
            "let k = \"\(TrustPromptScan.banned[1])\"",
            "let k = \"AXTrusted\" + \"Check\" +\n \"OptionPrompt\"",
        ]
        for text in planted {
            let tree = [SourceFile(path: "HCClient/Nested/Planted.swift", text: text)]
            #expect(!TrustPromptScan.violations(tree, keepStrings: true).isEmpty, "\(text)")
        }
        let commented = "// \(TrustPromptScan.banned[0])\nlet a = 1"
        let comment = [SourceFile(path: "HCClient/C.swift", text: commented)]
        #expect(TrustPromptScan.violations(comment, keepStrings: true).isEmpty)
    }
}
