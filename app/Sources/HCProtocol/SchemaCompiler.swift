import Foundation

/// A schema that can't be loaded. Fail closed: the client exits rather than run with a partial validator.
public struct HCSchemaLoadError: Error, Sendable, Equatable, CustomStringConvertible {
    public let document: String
    public let reason: String

    public var description: String { "protocol schema \(document): \(reason)" }
}

/// Compiles schema documents into `SchemaNode`s keyed "<$id>#" (root) and "<$id>#/$defs/<name>".
/// Unknown keywords are a load error; `$schema`, `$id` and `$defs` are accepted at a document root only.
struct SchemaCompiler {
    static let dialect = "https://json-schema.org/draft/2020-12/schema"
    static let annotations: Set<String> = ["title", "description"]
    static let rootOnly: Set<String> = ["$schema", "$id", "$defs"]
    static let keywords: Set<String> = [
        "type", "$ref", "properties", "required", "additionalProperties", "const", "enum", "anyOf", "allOf",
        "oneOf", "not", "if", "then", "else", "minimum", "maximum", "minLength", "maxLength", "pattern",
        "items", "minItems", "maxItems", "uniqueItems",
    ]

    private(set) var registry: [String: SchemaNode] = [:]
    private var refs: [(key: String, document: String)] = []
    private var document = ""

    /// Compiles every document, then checks every `$ref` resolves.
    static func compile(_ documents: [JSONValue]) throws(HCSchemaLoadError) -> [String: SchemaNode] {
        var compiler = SchemaCompiler()
        for document in documents { try compiler.add(document) }
        for ref in compiler.refs where compiler.registry[ref.key] == nil {
            throw HCSchemaLoadError(document: ref.document, reason: "unresolved $ref")
        }
        return compiler.registry
    }

    private mutating func add(_ value: JSONValue) throws(HCSchemaLoadError) {
        guard case .object(let root) = value, case .string(let id)? = root["$id"] else {
            throw HCSchemaLoadError(document: "?", reason: "document has no $id")
        }
        document = id
        guard root["$schema"] == .string(Self.dialect) else { throw fail("$schema is not 2020-12") }
        guard registry["\(id)#"] == nil else { throw fail("duplicate $id") }
        if let defs = root["$defs"] {
            guard case .object(let entries) = defs else { throw fail("$defs is not an object") }
            for entry in entries.members {
                registry["\(id)#/$defs/\(entry.key)"] = try node(entry.value)
            }
        }
        registry["\(id)#"] = try node(value, isRoot: true)
    }

    private func fail(_ reason: String) -> HCSchemaLoadError {
        HCSchemaLoadError(document: document, reason: reason)
    }

    private mutating func node(_ value: JSONValue, isRoot: Bool = false) throws(HCSchemaLoadError)
        -> SchemaNode
    {
        if case .bool(let flag) = value { return SchemaNode(boolean: flag) }
        guard case .object(let object) = value else { throw fail("subschema is not an object or boolean") }
        var b = SchemaNode.Builder()
        for member in object.members {
            let (key, value) = (member.key, member.value)
            if Self.annotations.contains(key) || (isRoot && Self.rootOnly.contains(key)) { continue }
            guard Self.keywords.contains(key) else { throw fail("unsupported keyword \(key)") }
            try apply(key, value, to: &b)
        }
        return SchemaNode(b)
    }

    private mutating func apply(_ key: String, _ value: JSONValue, to b: inout SchemaNode.Builder)
        throws(HCSchemaLoadError)
    {
        switch key {
        case "type": b.types = try strings(value, key)
        case "$ref": b.ref = try resolve(value)
        case "properties":
            guard case .object(let props) = value else { throw fail("properties is not an object") }
            for prop in props.members {
                b.properties.append(.init(name: prop.key, schema: try node(prop.value)))
            }
        case "required": b.required = try strings(value, key)
        case "additionalProperties":
            guard case .bool(let allowed) = value else { throw fail("additionalProperties must be boolean") }
            b.closed = !allowed
        case "const": b.constant = value
        case "enum":
            guard case .array(let options) = value else { throw fail("enum is not an array") }
            b.enumeration = options
        case "allOf": b.allOf = try list(value, key)
        case "anyOf": b.anyOf = try list(value, key)
        case "oneOf": b.oneOf = try list(value, key)
        case "not": b.not = try node(value)
        case "if": b.ifSchema = try node(value)
        case "then": b.thenSchema = try node(value)
        case "else": b.elseSchema = try node(value)
        case "minimum": b.minimum = try integer(value, key)
        case "maximum": b.maximum = try integer(value, key)
        case "minLength": b.minLength = Int(try integer(value, key))
        case "maxLength": b.maxLength = Int(try integer(value, key))
        case "minItems": b.minItems = Int(try integer(value, key))
        case "maxItems": b.maxItems = Int(try integer(value, key))
        case "uniqueItems":
            guard case .bool(let flag) = value else { throw fail("uniqueItems must be boolean") }
            b.uniqueItems = flag
        case "items": b.items = try node(value)
        case "pattern":
            guard case .string(let source) = value, let regex = try? NSRegularExpression(pattern: source)
            else {
                throw fail("bad pattern")
            }
            b.pattern = regex
        default: throw fail("unsupported keyword \(key)")
        }
    }

    private func strings(_ value: JSONValue, _ key: String) throws(HCSchemaLoadError) -> [String] {
        if case .string(let one) = value { return [one] }
        guard case .array(let items) = value else { throw fail("\(key) is not a string list") }
        var out: [String] = []
        for item in items {
            guard case .string(let text) = item else { throw fail("\(key) is not a string list") }
            out.append(text)
        }
        return out
    }

    private func integer(_ value: JSONValue, _ key: String) throws(HCSchemaLoadError) -> Int64 {
        guard case .int(let number) = value else { throw fail("\(key) is not an integer") }
        return number
    }

    private mutating func list(_ value: JSONValue, _ key: String) throws(HCSchemaLoadError) -> [SchemaNode] {
        guard case .array(let items) = value, !items.isEmpty else { throw fail("\(key) is not a list") }
        var out: [SchemaNode] = []
        for item in items { out.append(try node(item)) }
        return out
    }

    /// Resolves a `$ref` against the document's `$id`. Only "<doc>" and "<doc>#/$defs/<name>" are supported.
    private mutating func resolve(_ value: JSONValue) throws(HCSchemaLoadError) -> String {
        guard case .string(let ref) = value else { throw fail("$ref is not a string") }
        let parts = ref.split(separator: "#", maxSplits: 1, omittingEmptySubsequences: false)
        let fragment = parts.count > 1 ? String(parts[1]) : ""
        var target = document
        if !parts[0].isEmpty {
            guard let url = URL(string: String(parts[0]), relativeTo: URL(string: document)) else {
                throw fail("bad $ref")
            }
            target = url.absoluteURL.absoluteString
        }
        guard fragment.isEmpty || fragment.hasPrefix("/$defs/") else {
            throw fail("unsupported $ref fragment")
        }
        let key = "\(target)#\(fragment)"
        refs.append((key, document))
        return key
    }
}
