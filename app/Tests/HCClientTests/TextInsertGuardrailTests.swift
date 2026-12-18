import Foundation
import Testing

/// F058 guardrails (contract § 4 guardrails, Rev 2 R2): the range insert never posts keys (no keystroke
/// fallback, F039 note), and compares field text only through the byte-exact UTF-16 helper.
struct TextInsertGuardrailTests {
    static let path = "HCClient/TextInsert.swift"
    static let bannedTokens = ["ledger.", "sink", "post", "Key" + "Combo", "HeldInput", "CG" + "Event"]
    /// `String ==` on field text would treat é and e+◌́ as equal (R2): the text values never meet `==`/`!=`.
    static let textNames = ["before", "after", "expected", "now", "value", "text"]

    static func violations(_ text: String) -> [String] {
        let code = SwiftSource.code(text)
        var found = bannedTokens.filter { code.contains($0) }
        for name in textNames {
            for op in ["==", "!="]
            where code.contains("\(name) \(op) ") || code.contains(" \(op) \(name)\n")
                || code.contains(" \(op) \(name) ") || code.contains(" \(op) \(name))")
            {
                found.append("\(name) \(op)")
            }
        }
        if !code.contains("UTF16Bytes.same(") { found.append("no byte-exact helper") }
        return found
    }

    @Test func theRangeInsertNeverPostsKeysAndComparesBytes() throws {
        let files = try SwiftSource.files(under: ActGuardrailTests.sources)
        let file = try #require(files.first { $0.path == Self.path })
        #expect(Self.violations(file.text) == [])
    }

    @Test func plantedViolationsAreCaught() {
        let clean = "let ok = UTF16Bytes.same(a, b)\n"
        #expect(Self.violations(clean) == [])
        #expect(!Self.violations(clean + "ledger.down(x)\n").isEmpty)
        #expect(!Self.violations(clean + "if after == expected { }\n").isEmpty)
        #expect(!Self.violations(clean + "guard now != before else { }\n").isEmpty)
        #expect(!Self.violations("let x = 1\n").isEmpty)
    }
}
