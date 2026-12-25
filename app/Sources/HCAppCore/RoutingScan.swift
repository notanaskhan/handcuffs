/// F154 D2 (b) (docs/sprints/F154.md § 0.4, Rev 2.1 notes 3–4): the planner's provider from a routing file the
/// app didn't write, or nil. Not a TOML parser: a whole-file line grammar that is a strict subset of TOML, in
/// which every accepted file means what it says, so the answer can only agree with the brain's `tomllib` or be
/// nil (tests/golden/routing_scan, checked against `tomllib` by tests/unit/setup). The whole file must be:
///
/// - UTF-8 without a BOM or NUL; LF or CRLF line ends (a lone CR fails);
/// - blank lines; comments `#…` without control characters other than tab;
/// - bare table headers `[name]` (no `[[…]]`, dots, quotes or inner spaces), each at most once;
/// - bare `key = value` lines (no dots or quotes in the key), each key at most once per table, never before the
///   first header, where the value is a basic string without escapes, a literal string, true/false, or a plain
///   decimal (no leading zeros, `_`, exponent, hex, inf or nan), optionally followed by a comment.
///
/// The answer is `[planner] provider`, which must be exactly one catalog id, with no `key_env` in that table
/// (a custom key name gets nothing from the app: ADR 0042 residual risk 7). Anything else is nil.
public enum RoutingScan {
    /// What the scan found: the planner's provider, and (security L3) whether any table sets
    /// `allow_custom_host = true`, so the menu can say "custom host".
    public struct Planner: Sendable, Equatable {
        public let provider: String
        public let customHost: Bool
        /// ADR 0088: `[stt] provider = "deepgram"` with `mode = "cloud"` and no custom `key_env`: the spawn
        /// also gets the Deepgram key from the Keychain (`streamsSpeech` is the disclosure's wider check).
        public var cloudSpeech = false
    }

    public static func plannerProvider(_ bytes: [UInt8]) -> String? { planner(bytes)?.provider }

    /// ADR 0088 security pass: whether the brain would stream speech (`[stt] provider = "deepgram"`,
    /// `mode = "cloud"`, any `key_env`), for the menu's disclosure. Nil-safe: an unreadable file says no.
    public static func streamsSpeech(_ bytes: [UInt8]) -> Bool {
        guard let tables = tables(bytes) else { return false }
        return isCloudSpeech(tables["stt"] ?? [:])
    }

    static func isCloudSpeech(_ stt: [String: String]) -> Bool {
        ["\"deepgram\"", "'deepgram'"].contains(stt["provider"] ?? "")
            && ["\"cloud\"", "'cloud'"].contains(stt["mode"] ?? "")
    }

    public static func planner(_ bytes: [UInt8]) -> Planner? {
        guard let tables = tables(bytes), let planner = tables["planner"], planner["key_env"] == nil,
            let raw = planner["provider"],
            raw.count >= 2, let quote = raw.first, quote == "\"" || quote == "'", raw.last == quote
        else { return nil }
        let id = String(raw.dropFirst().dropLast())
        guard ModelCatalog.provider(id) != nil else { return nil }
        let custom = tables.values.contains { $0["allow_custom_host"] == "true" }
        let stt = tables["stt"] ?? [:]
        let cloud = stt["key_env"] == nil && isCloudSpeech(stt)  // a custom key name gets no key from the app
        return Planner(provider: id, customHost: custom, cloudSpeech: cloud)
    }

    static func tables(_ bytes: [UInt8]) -> [String: [String: String]]? {
        guard !bytes.isEmpty, !bytes.starts(with: [0xEF, 0xBB, 0xBF]), !bytes.contains(0),
            let text = String(validating: bytes, as: UTF8.self)
        else { return nil }
        var tables: [String: [String: String]] = [:]
        var current: String?
        // By scalars: as Characters, CRLF is one grapheme and would never split on "\n".
        var lines = text.unicodeScalars.split(separator: "\n", omittingEmptySubsequences: false).map(
            Array.init)
        if lines.last?.isEmpty == true { lines.removeLast() }
        for var scalars in lines {
            if scalars.last == "\r" { scalars.removeLast() }
            if scalars.contains("\r") { return nil }
            let line = String(String.UnicodeScalarView(scalars))
            switch classify(line) {
            case .none: return nil
            case .some(.skip): continue
            case .some(.header(let name)):
                guard tables[name] == nil else { return nil }
                tables[name] = [:]
                current = name
            case .some(.pair(let key, let value)):
                guard let table = current, tables[table]?[key] == nil else { return nil }
                tables[table]?[key] = value
            }
        }
        return tables
    }

    enum Line: Equatable {
        case skip
        case header(String)
        /// The raw value token (strings keep their quotes, so a string is told apart from a number).
        case pair(String, String)
    }

    static func classify(_ line: String) -> Line? {
        let body = Array(line.unicodeScalars)
        var index = 0
        func spaces() {
            while index < body.count && (body[index] == " " || body[index] == "\t") { index += 1 }
        }
        func rest() -> Bool {  // optional spaces, then an optional comment, then the end
            spaces()
            if index == body.count { return true }
            guard body[index] == "#" else { return false }
            return body[(index + 1)...].allSatisfy(commentOK)
        }
        spaces()
        if index == body.count { return .skip }
        if body[index] == "#" { return body[(index + 1)...].allSatisfy(commentOK) ? .skip : nil }
        if body[index] == "[" {
            index += 1
            let name = take(body, &index, bareName)
            guard !name.isEmpty, index < body.count, body[index] == "]" else { return nil }
            index += 1
            return rest() ? .header(name) : nil
        }
        let key = take(body, &index, bareKey)
        guard !key.isEmpty else { return nil }
        spaces()
        guard index < body.count, body[index] == "=" else { return nil }
        index += 1
        spaces()
        guard let value = value(body, &index), rest() else { return nil }
        return .pair(key, value)
    }

    static func value(_ body: [Unicode.Scalar], _ index: inout Int) -> String? {
        guard index < body.count else { return nil }
        let start = index
        let first = body[index]
        if first == "\"" || first == "'" {
            index += 1
            while index < body.count && body[index] != first {
                let scalar = body[index]
                if scalar.value < 0x20 && scalar != "\t" || scalar.value == 0x7f { return nil }
                if first == "\"" && scalar == "\\" { return nil }  // no escapes
                index += 1
            }
            guard index < body.count else { return nil }
            index += 1
            if first == "\"", index < body.count, body[index] == "\"" { return nil }  // a `"""` start
            if first == "'", index < body.count, body[index] == "'" { return nil }
            return String(String.UnicodeScalarView(body[start..<index]))
        }
        let token = String(
            String.UnicodeScalarView(body[start...].prefix { $0 != " " && $0 != "\t" && $0 != "#" }))
        index += token.unicodeScalars.count
        return token == "true" || token == "false" || decimal(token) ? token : nil
    }

    static func decimal(_ token: String) -> Bool {
        var digits = Substring(token)
        if digits.first == "+" || digits.first == "-" { digits = digits.dropFirst() }
        let parts = digits.split(separator: ".", maxSplits: 1, omittingEmptySubsequences: false)
        let whole = parts[0]
        guard !whole.isEmpty, whole.allSatisfy(\.isASCIIDigit), whole == "0" || whole.first != "0" else {
            return false
        }
        if parts.count == 2 { return !parts[1].isEmpty && parts[1].allSatisfy(\.isASCIIDigit) }
        return true
    }

    static func take(_ body: [Unicode.Scalar], _ index: inout Int, _ allowed: (Unicode.Scalar) -> Bool)
        -> String
    {
        let start = index
        while index < body.count && allowed(body[index]) { index += 1 }
        return String(String.UnicodeScalarView(body[start..<index]))
    }

    static func bareName(_ scalar: Unicode.Scalar) -> Bool { ("a"..."z").contains(scalar) || scalar == "_" }

    static func bareKey(_ scalar: Unicode.Scalar) -> Bool {
        ("a"..."z").contains(scalar) || ("A"..."Z").contains(scalar) || ("0"..."9").contains(scalar)
            || scalar == "_" || scalar == "-"
    }

    /// TOML comments allow tab but no other control character (U+0000–U+0008, U+000A–U+001F, U+007F).
    static func commentOK(_ scalar: Unicode.Scalar) -> Bool {
        scalar == "\t" || (scalar.value >= 0x20 && scalar.value != 0x7f)
    }
}

extension Character {
    var isASCIIDigit: Bool { isASCII && isNumber }
}
