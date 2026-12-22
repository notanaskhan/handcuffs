import Foundation
import Testing

/// keystroke-typing (F184): the typing fallback's Return only ever goes out under Shift (a soft line break,
/// never a send), it never posts mouse buttons, never writes AX text itself, and it is reached only from the
/// insert and set executors.
struct TextTypeGuardrailTests {
    static let path = "HCClient/TextType.swift"

    static func violations(_ text: String) -> [String] {
        let code = SwiftSource.squeezed(text)
        var found: [String] = []
        if code.components(separatedBy: "Self.returnKey").count != 2
            || !code.contains("[(.modifier(.shift),[]),(.key(Self.returnKey),[])]")
        {
            found.append("return without shift")
        }
        for token in [".button(", "setSelectedText(", "setSelectedRange(", "setFocused(", "KeyCombo"]
        where code.contains(token) {
            found.append(token)
        }
        return found
    }

    @Test func returnOnlyUnderShiftAndNoOtherEffects() throws {
        let files = try SwiftSource.files(under: ActGuardrailTests.sources)
        let file = try #require(files.first { $0.path == Self.path })
        #expect(Self.violations(file.text) == [])
        let callers = files.filter { SwiftSource.code($0.text).contains("TextType(executor:") }.map(\.path)
            .sorted()
        #expect(callers == ["HCClient/TextInsert.swift", "HCClient/TextSet.swift"])
    }

    @Test func plantedViolationsAreCaught() {
        let clean = "case .lineBreak: sequence = [(.modifier(.shift), []), (.key(Self.returnKey), [])]\n"
        #expect(Self.violations(clean) == [])
        #expect(!Self.violations(clean + "let x = [(.key(Self.returnKey), [])]\n").isEmpty)
        #expect(!Self.violations(clean + "ledger.down(.button(.left))\n").isEmpty)
        #expect(!Self.violations("let x = 1\n").isEmpty)
    }
}
