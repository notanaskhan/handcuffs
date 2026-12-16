import Foundation
import Testing

@testable import HCProtocol

/// Golden strings: what Python's json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)
/// writes for the same value.
@Suite struct CanonicalJSONTests {
    func canonical(_ text: String) throws -> String {
        String(decoding: try CanonicalJSON.write(try StrictJSON.parse(Data(json: text))), as: UTF8.self)
    }

    @Test func sortsKeysByCodePoint() throws {
        // Python: sorted(["b", "B", "a", "_", "1", "é", "Z", "aa", "\U0001f600", "\u2028"]).
        let input = #"{"b":1,"B":2,"a":3,"_":4,"1":5,"\u00e9":6,"Z":7,"aa":8,"\ud83d\ude00":9,"\u2028":10}"#
        #expect(
            try canonical(input)
                == "{\"1\":5,\"B\":2,\"Z\":7,\"_\":4,\"a\":3,\"aa\":8,\"b\":1,\"é\":6,\"\u{2028}\":10,\"😀\":9}"
        )
    }

    @Test func sortsNonNFCKeysByCodePointNotSwiftStringOrder() throws {
        // Python: sorted(["\u00e9", "e\u0301", "f", "\u212a", "K", "Z"]) == ["K", "Z", "e\u0301", "f", "\u00e9", "\u212a"].
        // Swift's String `<` treats U+00E9/e+U+0301 and K/U+212A as equal (canonical equivalence); bytes don't.
        let input = #"{"\u00e9":1,"e\u0301":2,"f":3,"\u212a":4,"K":5,"Z":6}"#
        let expected = "{\"K\":5,\"Z\":6,\"e\u{301}\":2,\"f\":3,\"\u{E9}\":1,\"\u{212A}\":4}"
        #expect(Array(try canonical(input).utf8) == Array(expected.utf8))
    }

    @Test func sortsNestedObjectsAndKeepsArrayOrder() throws {
        #expect(
            try canonical(#"{ "z": [3, 1, {"y": 1, "x": 2}], "a": null }"#)
                == #"{"a":null,"z":[3,1,{"x":2,"y":1}]}"#)
    }

    @Test func escapesLikePython() throws {
        #expect(try canonical(#""\"\\\/\b\f\n\r\t""#) == #""\"\\/\b\f\n\r\t""#)
        #expect(try canonical(#""\u0000\u0001\u001f\u000b\u001B""#) == #""\u0000\u0001\u001f\u000b\u001b""#)
    }

    @Test func writesEveryOtherCharacterRaw() throws {
        #expect(
            try canonical(#""\u007f\u0080\u00e9\u2028\u2029\ufeff\ud83d\ude00""#)
                == "\"\u{7F}\u{80}é\u{2028}\u{2029}\u{FEFF}😀\"")
        #expect(try canonical(#""a/b <tag> &amp; '""#) == #""a/b <tag> &amp; '""#)
    }

    @Test func writesEveryC0ControlLikePython() throws {
        let named: [UInt8: String] = [0x08: "\\b", 0x09: "\\t", 0x0A: "\\n", 0x0C: "\\f", 0x0D: "\\r"]
        for byte in UInt8(0)..<0x20 {
            let expected = named[byte] ?? String(format: "\\u%04x", byte)
            let value = JSONValue.string(String(Unicode.Scalar(byte)))
            #expect(try CanonicalJSON.write(value) == Data(json: "\"\(expected)\""))
        }
    }

    @Test func writesIntegersAndLiterals() throws {
        #expect(
            try canonical("[0, -0, -1, 9223372036854775807, -9223372036854775808, true, false, null]")
                == "[0,0,-1,9223372036854775807,-9223372036854775808,true,false,null]")
        #expect(try canonical("{}") == "{}")
        #expect(try canonical("[]") == "[]")
    }
}
