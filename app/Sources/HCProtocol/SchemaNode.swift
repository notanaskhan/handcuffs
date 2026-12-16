import Foundation

/// One compiled JSON Schema (2020-12) subschema, limited to the keywords protocol v1 uses.
final class SchemaNode: Sendable {
    struct Property: Sendable {
        let name: String
        let schema: SchemaNode
    }

    /// `true` / `false` boolean schema; nil for an object schema.
    let boolean: Bool?
    let types: [String]?
    /// Registry key "<absolute document id>#<fragment>".
    let ref: String?
    let properties: [Property]
    let required: [String]
    /// `additionalProperties: false`. Only the boolean form is supported, so error pointers never contain
    /// a key the schema doesn't name.
    let closed: Bool
    let constant: JSONValue?
    let enumeration: [JSONValue]?
    let allOf: [SchemaNode]
    let anyOf: [SchemaNode]
    let oneOf: [SchemaNode]
    let not: SchemaNode?
    let ifSchema: SchemaNode?
    let thenSchema: SchemaNode?
    let elseSchema: SchemaNode?
    let minimum: Int64?
    let maximum: Int64?
    let minLength: Int?
    let maxLength: Int?
    let pattern: NSRegularExpression?
    let items: SchemaNode?
    let minItems: Int?
    let maxItems: Int?
    let uniqueItems: Bool

    init(boolean: Bool) {
        self.boolean = boolean
        (types, ref, constant, enumeration, not, ifSchema, thenSchema, elseSchema) =
            (nil, nil, nil, nil, nil, nil, nil, nil)
        (properties, required, closed, allOf, anyOf, oneOf) = ([], [], false, [], [], [])
        (minimum, maximum, minLength, maxLength, pattern) = (nil, nil, nil, nil, nil)
        (items, minItems, maxItems, uniqueItems) = (nil, nil, nil, false)
    }

    init(_ b: Builder) {
        boolean = nil
        (types, ref, properties, required, closed) = (b.types, b.ref, b.properties, b.required, b.closed)
        (constant, enumeration, allOf, anyOf, oneOf) = (b.constant, b.enumeration, b.allOf, b.anyOf, b.oneOf)
        (not, ifSchema, thenSchema, elseSchema) = (b.not, b.ifSchema, b.thenSchema, b.elseSchema)
        (minimum, maximum, minLength, maxLength, pattern) =
            (b.minimum, b.maximum, b.minLength, b.maxLength, b.pattern)
        (items, minItems, maxItems, uniqueItems) = (b.items, b.minItems, b.maxItems, b.uniqueItems)
    }

    struct Builder {
        var types: [String]?
        var ref: String?
        var properties: [Property] = []
        var required: [String] = []
        var closed = false
        var constant: JSONValue?
        var enumeration: [JSONValue]?
        var allOf: [SchemaNode] = []
        var anyOf: [SchemaNode] = []
        var oneOf: [SchemaNode] = []
        var not: SchemaNode?
        var ifSchema: SchemaNode?
        var thenSchema: SchemaNode?
        var elseSchema: SchemaNode?
        var minimum: Int64?
        var maximum: Int64?
        var minLength: Int?
        var maxLength: Int?
        var pattern: NSRegularExpression?
        var items: SchemaNode?
        var minItems: Int?
        var maxItems: Int?
        var uniqueItems = false
    }
}
