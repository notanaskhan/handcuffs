import Foundation
import Testing

@testable import HCProtocol

@Suite struct StrictJSONTests {
    func parse(_ text: String) throws(HCProtocolError) -> JSONValue {
        try StrictJSON.parse(Data(json: text))
    }

    func rejects(_ text: String, _ keyword: String? = nil, sourceLocation: SourceLocation = #_sourceLocation)
    {
        do {
            let value = try parse(text)
            Issue.record("accepted \(value)", sourceLocation: sourceLocation)
        } catch {
            #expect(error.stage == .parse, sourceLocation: sourceLocation)
            if let keyword { #expect(error.keyword == keyword, sourceLocation: sourceLocation) }
        }
    }

    @Test func parsesEveryValueKind() throws {
        let value = try parse(#" {"a": [1, -2, true, false, null, "x"], "b": {}} "#)
        let expected = JSONObject([
            ("a", .array([.int(1), .int(-2), .bool(true), .bool(false), .null, .string("x")])),
            ("b", .object(JSONObject([])!)),
        ])!
        #expect(value == .object(expected))
    }

    @Test func rejectsDuplicateKeys() {
        rejects(#"{"a":1,"a":2}"#, "duplicate_key")
        rejects(#"{"x":{"k":1,"k":1}}"#, "duplicate_key")
    }

    @Test func keysCompareByCodePointNotCanonicalEquivalence() throws {
        // U+212A KELVIN SIGN is canonically equivalent to "K" in Swift, but a different key in JSON.
        let value = try parse("{\"K\":1,\"\u{212A}\":2,\"e\u{301}\":3,\"\u{E9}\":4}")
        guard case .object(let object) = value else { return #expect(Bool(false)) }
        #expect(object.count == 4)
        #expect(JSONValue.string("K") != .string("\u{212A}"))
    }

    @Test func rejectsFloatsAndExponents() {
        for text in ["1.0", "1e3", "-0.0", "1E+2", "0.5", "1.5e-3"] { rejects(text, "number") }
    }

    @Test func rejectsIntegersOutsideInt64() throws {
        rejects("9223372036854775808", "number")
        rejects("-9223372036854775809", "number")
        #expect(try parse("9223372036854775807") == .int(Int64.max))
        #expect(try parse("-9223372036854775808") == .int(Int64.min))
    }

    @Test func acceptsMinusZeroAsZero() throws {
        #expect(try parse("-0") == .int(0))
    }

    @Test func rejectsMalformedNumbers() {
        for text in ["01", "-01", "-", "+1", "NaN", "Infinity", "-Infinity", "1.", ".5", "1e", "0x10"] {
            rejects(text)
        }
    }

    @Test func rejectsLoneSurrogates() {
        rejects(#""\ud800""#, "surrogate")
        rejects(#""\udc00""#, "surrogate")
        rejects(#""\ud800x""#, "surrogate")
        rejects(#""\ud800A""#, "surrogate")
        // Raw UTF-8 encoding of U+D800 is invalid UTF-8.
        var raw = Data(json: "\"")
        raw.append(contentsOf: [0xED, 0xA0, 0x80, 0x22])
        #expect(throws: HCProtocolError(stage: .parse, keyword: "utf8")) { try StrictJSON.parse(raw) }
    }

    @Test func acceptsSurrogatePairs() throws {
        #expect(try parse(#""😀""#) == .string("😀"))
    }

    @Test func rejectsInvalidUTF8() {
        for bytes: [UInt8] in [
            [0xFF], [0xC0, 0x80], [0xE0, 0x80, 0x80], [0xF4, 0x90, 0x80, 0x80], [0xC3], [0x80],
        ] {
            var data = Data(json: "\"")
            data.append(contentsOf: bytes + [0x22])
            #expect(throws: HCProtocolError.self) { try StrictJSON.parse(data) }
        }
    }

    @Test func rejectsABOM() {
        var data = Data([0xEF, 0xBB, 0xBF])
        data.append(Data(json: "{}"))
        #expect(throws: HCProtocolError(stage: .parse, keyword: "bom")) { try StrictJSON.parse(data) }
    }

    @Test func rejectsTrailingData() {
        rejects("{} x", "trailing_data")
        rejects("{}{}", "trailing_data")
        rejects("1 2", "trailing_data")
    }

    @Test func enforcesDepth() throws {
        let ok = String(repeating: "[", count: 64) + String(repeating: "]", count: 64)
        #expect(throws: Never.self) { try parse(ok) }
        rejects(String(repeating: "[", count: 65) + String(repeating: "]", count: 65), "depth")
        rejects(String(repeating: "{\"a\":", count: 65) + "1" + String(repeating: "}", count: 65), "depth")
    }

    @Test func rejectsRawControlCharactersInStrings() {
        for scalar in 0..<0x20 {
            rejects("\"a\(Character(Unicode.Scalar(UInt8(scalar))))\"", "control_character")
        }
    }

    @Test func rejectsBadEscapes() {
        rejects(#""\x41""#, "escape")
        rejects(#""\u12G4""#, "escape")
        rejects(#""\u12""#, "escape")
        rejects(#""\'""#, "escape")
    }

    @Test func rejectsEmptyInput() {
        rejects("", "empty")
        rejects(" \n\t\r ", "empty")
    }

    @Test func rejectsNonJSONWhitespaceAndLiterals() {
        rejects("\u{A0}{}")
        rejects("\u{0B}{}")
        rejects("{\u{0C}}")
        rejects("tru")
        rejects("nul")
        rejects("True")
        rejects("[1,]")
        rejects("{\"a\":1,}")
        rejects("{a:1}")
        rejects("'x'")
    }

    @Test func decodesEscapes() throws {
        #expect(
            try parse(#""\"\\\/\b\f\n\r\t\u00e9\u2028""#) == .string("\"\\/\u{8}\u{C}\n\r\t\u{E9}\u{2028}"))
    }

    @Test func passesUnusualCharactersThroughUnchanged() throws {
        // U+2028/U+2029 (JS line terminators), U+FEFF inside a string, U+0085, NBSP and non-BMP.
        for text in ["\u{2028}", "\u{2029}", "\u{FEFF}", "\u{85}", "\u{A0}", "𝄞", "\u{7F}"] {
            let value = try parse("\"\(text)\"")
            #expect(value == .string(text))
            #expect(try CanonicalJSON.write(value) == Data(json: "\"\(text)\""))
        }
    }

    @Test func diagnosticModeKeepsUnrepresentableNumbers() throws {
        let data = Data(json: "[1.5, 9223372036854775808, -9223372036854775809, 1e3]")
        let value = try StrictJSON.parse(data, maxDepth: 64, numbers: .diagnostic)
        guard case .array(let all) = value else { return #expect(Bool(false)) }
        #expect(all[0] != all[0])  // an unrepresentable number equals nothing, not even itself
        let kinds: [UnrepresentableNumber] = [
            .init(isInteger: false, isNegative: false), .init(isInteger: true, isNegative: false),
            .init(isInteger: true, isNegative: true), .init(isInteger: false, isNegative: false),
        ]
        for (item, kind) in zip(all, kinds) {
            guard case .unrepresentableNumber(let number) = item else { return #expect(Bool(false)) }
            #expect(number == kind)
        }
        guard case .array(let items) = value, case .unrepresentableNumber(let big) = items[1] else {
            return #expect(Bool(false))
        }
        #expect(big.isInteger && !big.isNegative)
        #expect(throws: HCProtocolError(stage: .model, keyword: "number")) { try CanonicalJSON.write(value) }
    }
}
