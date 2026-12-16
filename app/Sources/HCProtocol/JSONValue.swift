/// A parsed JSON value (RFC 8259) restricted to what protocol v1 can carry: integers fit Int64, strings
/// are valid Unicode. Strings and keys compare by code points (UTF-8 bytes), never by Swift's canonical
/// equivalence, so "\u{212A}" (Kelvin) is not "K" here, exactly as in Python.
public enum JSONValue: Sendable, Equatable {
    case null
    case bool(Bool)
    case int(Int64)
    case string(String)
    case array([JSONValue])
    case object(JSONObject)
    /// Only produced by the diagnostic parse inside decode, so a float or an out-of-range integer is
    /// reported by the schema stage with the right keyword. Never valid: CanonicalJSON refuses to write it.
    case unrepresentableNumber(UnrepresentableNumber)

    public static func == (lhs: JSONValue, rhs: JSONValue) -> Bool {
        switch (lhs, rhs) {
        case (.null, .null): true
        case (.bool(let a), .bool(let b)): a == b
        case (.int(let a), .int(let b)): a == b
        case (.string(let a), .string(let b)): a.utf8.elementsEqual(b.utf8)
        case (.array(let a), .array(let b)): a == b
        case (.object(let a), .object(let b)): a == b
        default: false  // an unrepresentable number equals nothing, not even itself
        }
    }
}

/// A number the protocol cannot carry: a fraction/exponent, or an integer outside Int64.
public struct UnrepresentableNumber: Sendable, Equatable {
    /// True when the literal has no fraction or exponent (an integer too large for Int64).
    public let isInteger: Bool
    public let isNegative: Bool
}

/// A JSON object with unique keys, kept sorted by code point (the canonical order).
public struct JSONObject: Sendable, Equatable {
    public struct Member: Sendable, Equatable {
        public let key: String
        public let value: JSONValue

        public static func == (lhs: Member, rhs: Member) -> Bool {
            lhs.key.utf8.elementsEqual(rhs.key.utf8) && lhs.value == rhs.value
        }
    }

    public let members: [Member]

    /// Fails (returns nil) on a duplicate key.
    public init?(_ pairs: [(String, JSONValue)]) {
        let sorted = pairs.map { Member(key: $0.0, value: $0.1) }.sorted { codePointLess($0.key, $1.key) }
        for index in sorted.indices.dropFirst()
        where sorted[index].key.utf8.elementsEqual(sorted[index - 1].key.utf8) {
            return nil
        }
        members = sorted
    }

    public var count: Int { members.count }

    public subscript(key: String) -> JSONValue? {
        members.first { $0.key.utf8.elementsEqual(key.utf8) }?.value
    }
}

/// Python's `sort_keys` order: code point order, which UTF-8 byte order preserves.
func codePointLess(_ a: String, _ b: String) -> Bool {
    a.utf8.lexicographicallyPrecedes(b.utf8)
}
