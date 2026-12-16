import Foundation

/// Strict RFC 8259 parser. Foundation's parsers can't see duplicate keys and accept 1.0 for Int, so the
/// protocol never feeds them raw bytes. Rejects: duplicate keys, fractions/exponents, integers outside
/// Int64, lone surrogates (raw or escaped), invalid UTF-8, a BOM, trailing data, depth over `maxDepth`,
/// leading zeros, `+`, NaN/Infinity, raw control characters in strings and bad escapes. `-0` is 0.
public enum StrictJSON {
    public static let defaultMaxDepth = 64

    /// Parses exactly one JSON value, optionally surrounded by JSON whitespace (space, tab, LF, CR).
    public static func parse(_ data: Data, maxDepth: Int = defaultMaxDepth) throws(HCProtocolError)
        -> JSONValue
    {
        try parse(data, maxDepth: maxDepth, numbers: .strict)
    }

    enum NumberMode {
        case strict
        /// Floats and out-of-range integers become `.unrepresentableNumber` so the schema stage can say why.
        case diagnostic
    }

    static func parse(_ data: Data, maxDepth: Int, numbers: NumberMode) throws(HCProtocolError) -> JSONValue {
        var parser = Parser(bytes: [UInt8](data), maxDepth: maxDepth, numbers: numbers)
        return try parser.document()
    }
}

private struct Parser {
    let bytes: [UInt8]
    let maxDepth: Int
    let numbers: StrictJSON.NumberMode
    var pos = 0
    var depth = 0

    init(bytes: [UInt8], maxDepth: Int, numbers: StrictJSON.NumberMode) {
        self.bytes = bytes
        self.maxDepth = maxDepth
        self.numbers = numbers
    }

    func fail(_ keyword: String) -> HCProtocolError {
        HCProtocolError(stage: .parse, keyword: keyword)
    }

    mutating func document() throws(HCProtocolError) -> JSONValue {
        if bytes.starts(with: [0xEF, 0xBB, 0xBF]) { throw fail("bom") }
        skipWhitespace()
        if pos == bytes.count { throw fail("empty") }
        let value = try value()
        skipWhitespace()
        if pos != bytes.count { throw fail("trailing_data") }
        return value
    }

    mutating func skipWhitespace() {
        while pos < bytes.count {
            switch bytes[pos] {
            case 0x20, 0x09, 0x0A, 0x0D: pos += 1
            default: return
            }
        }
    }

    mutating func value() throws(HCProtocolError) -> JSONValue {
        guard pos < bytes.count else { throw fail("syntax") }
        switch bytes[pos] {
        case UInt8(ascii: "{"): return try object()
        case UInt8(ascii: "["): return try array()
        case UInt8(ascii: "\""): return .string(try string())
        case UInt8(ascii: "t"):
            try literal("true")
            return .bool(true)
        case UInt8(ascii: "f"):
            try literal("false")
            return .bool(false)
        case UInt8(ascii: "n"):
            try literal("null")
            return .null
        case UInt8(ascii: "-"), UInt8(ascii: "0")...UInt8(ascii: "9"): return try number()
        default: throw fail("syntax")
        }
    }

    mutating func literal(_ word: StaticString) throws(HCProtocolError) {
        let count = word.utf8CodeUnitCount
        guard pos + count <= bytes.count else { throw fail("syntax") }
        for offset in 0..<count where bytes[pos + offset] != word.utf8Start[offset] { throw fail("syntax") }
        pos += count
    }

    mutating func enter() throws(HCProtocolError) {
        depth += 1
        if depth > maxDepth { throw fail("depth") }
        pos += 1
    }

    mutating func expect(_ byte: UInt8) throws(HCProtocolError) {
        skipWhitespace()
        guard pos < bytes.count, bytes[pos] == byte else { throw fail("syntax") }
        pos += 1
    }

    /// True when the next significant byte closes the container (and consumes it).
    mutating func closes(_ byte: UInt8) -> Bool {
        skipWhitespace()
        guard pos < bytes.count, bytes[pos] == byte else { return false }
        pos += 1
        return true
    }

    mutating func object() throws(HCProtocolError) -> JSONValue {
        try enter()
        var pairs: [(String, JSONValue)] = []
        if !closes(UInt8(ascii: "}")) {
            repeat {
                skipWhitespace()
                guard pos < bytes.count, bytes[pos] == UInt8(ascii: "\"") else { throw fail("syntax") }
                let key = try string()
                try expect(UInt8(ascii: ":"))
                skipWhitespace()
                pairs.append((key, try value()))
                skipWhitespace()
            } while try separator(closing: UInt8(ascii: "}"))
        }
        depth -= 1
        guard let object = JSONObject(pairs) else { throw fail("duplicate_key") }
        return .object(object)
    }

    mutating func array() throws(HCProtocolError) -> JSONValue {
        try enter()
        var items: [JSONValue] = []
        if !closes(UInt8(ascii: "]")) {
            repeat {
                skipWhitespace()
                items.append(try value())
                skipWhitespace()
            } while try separator(closing: UInt8(ascii: "]"))
        }
        depth -= 1
        return .array(items)
    }

    /// After a member: `,` continues (true), the closing bracket ends (false), anything else fails.
    mutating func separator(closing: UInt8) throws(HCProtocolError) -> Bool {
        guard pos < bytes.count else { throw fail("syntax") }
        let byte = bytes[pos]
        pos += 1
        if byte == UInt8(ascii: ",") { return true }
        if byte == closing { return false }
        throw fail("syntax")
    }

    mutating func number() throws(HCProtocolError) -> JSONValue {
        let negative = bytes[pos] == UInt8(ascii: "-")
        if negative { pos += 1 }
        let start = pos
        guard pos < bytes.count, isDigit(bytes[pos]) else { throw fail("syntax") }
        if bytes[pos] == UInt8(ascii: "0") {
            pos += 1  // a leading zero stands alone; "01" leaves "1" as trailing data
        } else {
            while pos < bytes.count, isDigit(bytes[pos]) { pos += 1 }
        }
        let intEnd = pos
        var fractional = false
        if pos < bytes.count, bytes[pos] == UInt8(ascii: ".") {
            pos += 1
            try digits()
            fractional = true
        }
        if pos < bytes.count, bytes[pos] == UInt8(ascii: "e") || bytes[pos] == UInt8(ascii: "E") {
            pos += 1
            if pos < bytes.count, bytes[pos] == UInt8(ascii: "+") || bytes[pos] == UInt8(ascii: "-") {
                pos += 1
            }
            try digits()
            fractional = true
        }
        if !fractional, let value = int64(bytes[start..<intEnd], negative: negative) { return .int(value) }
        guard numbers == .diagnostic else { throw fail("number") }
        return .unrepresentableNumber(UnrepresentableNumber(isInteger: !fractional, isNegative: negative))
    }

    mutating func digits() throws(HCProtocolError) {
        guard pos < bytes.count, isDigit(bytes[pos]) else { throw fail("syntax") }
        while pos < bytes.count, isDigit(bytes[pos]) { pos += 1 }
    }

    func int64(_ digits: ArraySlice<UInt8>, negative: Bool) -> Int64? {
        var value: Int64 = 0
        for digit in digits {
            let (shifted, overflow1) = value.multipliedReportingOverflow(by: 10)
            let delta = Int64(digit - UInt8(ascii: "0"))
            let (next, overflow2) =
                negative
                ? shifted.subtractingReportingOverflow(delta) : shifted.addingReportingOverflow(delta)
            if overflow1 || overflow2 { return nil }
            value = next
        }
        return value
    }

    func isDigit(_ byte: UInt8) -> Bool { byte >= UInt8(ascii: "0") && byte <= UInt8(ascii: "9") }

    mutating func string() throws(HCProtocolError) -> String {
        pos += 1  // opening quote
        var out: [UInt8] = []
        while true {
            guard pos < bytes.count else { throw fail("syntax") }
            let byte = bytes[pos]
            switch byte {
            case UInt8(ascii: "\""):
                pos += 1
                return String(decoding: out, as: UTF8.self)  // every byte was validated below
            case UInt8(ascii: "\\"):
                pos += 1
                appendScalar(try escape(), to: &out)
            case 0x00..<0x20:
                throw fail("control_character")
            case 0x20..<0x80:
                out.append(byte)
                pos += 1
            default:
                try utf8Sequence(into: &out)
            }
        }
    }

    mutating func escape() throws(HCProtocolError) -> Unicode.Scalar {
        guard pos < bytes.count else { throw fail("escape") }
        let byte = bytes[pos]
        pos += 1
        switch byte {
        case UInt8(ascii: "\""), UInt8(ascii: "\\"), UInt8(ascii: "/"): return Unicode.Scalar(byte)
        case UInt8(ascii: "b"): return "\u{08}"
        case UInt8(ascii: "f"): return "\u{0C}"
        case UInt8(ascii: "n"): return "\n"
        case UInt8(ascii: "r"): return "\r"
        case UInt8(ascii: "t"): return "\t"
        case UInt8(ascii: "u"):
            let unit = try hex4()
            if (0xDC00...0xDFFF).contains(unit) { throw fail("surrogate") }
            guard (0xD800...0xDBFF).contains(unit) else { return Unicode.Scalar(unit)! }
            guard bytes[pos...].starts(with: [UInt8(ascii: "\\"), UInt8(ascii: "u")]) else {
                throw fail("surrogate")
            }
            pos += 2
            let low = try hex4()
            guard (0xDC00...0xDFFF).contains(low) else { throw fail("surrogate") }
            return Unicode.Scalar(0x10000 + ((UInt32(unit) - 0xD800) << 10) + (UInt32(low) - 0xDC00))!
        default: throw fail("escape")
        }
    }

    mutating func hex4() throws(HCProtocolError) -> UInt16 {
        guard pos + 4 <= bytes.count else { throw fail("escape") }
        var value: UInt16 = 0
        for byte in bytes[pos..<pos + 4] {
            let digit: UInt8
            switch byte {
            case UInt8(ascii: "0")...UInt8(ascii: "9"): digit = byte - UInt8(ascii: "0")
            case UInt8(ascii: "a")...UInt8(ascii: "f"): digit = byte - UInt8(ascii: "a") + 10
            case UInt8(ascii: "A")...UInt8(ascii: "F"): digit = byte - UInt8(ascii: "A") + 10
            default: throw fail("escape")
            }
            value = value << 4 | UInt16(digit)
        }
        pos += 4
        return value
    }

    /// Copies one well-formed multi-byte UTF-8 sequence (RFC 3629: no overlongs, no surrogates, ≤ U+10FFFF).
    mutating func utf8Sequence(into out: inout [UInt8]) throws(HCProtocolError) {
        let lead = bytes[pos]
        let length: Int
        var range: ClosedRange<UInt8> = 0x80...0xBF  // allowed range of the second byte
        switch lead {
        case 0xC2...0xDF: length = 2
        case 0xE0:
            length = 3
            range = 0xA0...0xBF
        case 0xED:
            length = 3
            range = 0x80...0x9F  // excludes encoded surrogates
        case 0xE1...0xEC, 0xEE...0xEF: length = 3
        case 0xF0:
            length = 4
            range = 0x90...0xBF
        case 0xF1...0xF3: length = 4
        case 0xF4:
            length = 4
            range = 0x80...0x8F
        default: throw fail("utf8")
        }
        guard pos + length <= bytes.count, range.contains(bytes[pos + 1]) else { throw fail("utf8") }
        for offset in 2..<max(length, 2) where !(0x80...0xBF).contains(bytes[pos + offset]) {
            throw fail("utf8")
        }
        out.append(contentsOf: bytes[pos..<pos + length])
        pos += length
    }

    func appendScalar(_ scalar: Unicode.Scalar, to out: inout [UInt8]) {
        out.append(contentsOf: UTF8.encode(scalar)!)
    }
}
