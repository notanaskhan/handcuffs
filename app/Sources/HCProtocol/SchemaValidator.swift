import Foundation

/// Validates a `JSONValue` against compiled schemas and returns the first error, as (keyword, pointer)
/// the way jsonschema reports it: `$ref`, `allOf`, `properties`, `items` and `if/then/else` report the
/// inner error; `anyOf`, `oneOf`, `not` report themselves.
struct SchemaValidator: Sendable {
    let registry: [String: SchemaNode]

    func firstError(_ value: JSONValue, against key: String) -> HCProtocolError? {
        guard let node = registry[key] else { return HCProtocolError(stage: .schema, keyword: "$ref") }
        var path: [PathComponent] = []
        return check(node, value, &path)
    }

    func isValid(_ node: SchemaNode, _ value: JSONValue, _ path: inout [PathComponent]) -> Bool {
        check(node, value, &path) == nil
    }

    private func error(_ keyword: String, _ path: [PathComponent]) -> HCProtocolError {
        HCProtocolError(stage: .schema, pointer: jsonPointer(path), keyword: keyword)
    }

    func check(_ node: SchemaNode, _ value: JSONValue, _ path: inout [PathComponent]) -> HCProtocolError? {
        if let boolean = node.boolean { return boolean ? nil : error("false", path) }
        if let types = node.types, !types.contains(where: { Self.hasType(value, $0) }) {
            return error("type", path)
        }
        if let constant = node.constant, constant != value { return error("const", path) }
        if let options = node.enumeration, !options.contains(value) { return error("enum", path) }
        if let failure = checkNumber(node, value, path) ?? checkString(node, value, path) { return failure }
        if let failure = checkArray(node, value, &path) ?? checkObject(node, value, &path) { return failure }
        return checkApplicators(node, value, &path)
    }

    static func hasType(_ value: JSONValue, _ type: String) -> Bool {
        switch (type, value) {
        case ("null", .null), ("boolean", .bool), ("string", .string), ("array", .array), ("object", .object):
            true
        case ("integer", .int), ("number", .int), ("number", .unrepresentableNumber): true
        case ("integer", .unrepresentableNumber(let number)): number.isInteger
        default: false
        }
    }

    private func checkNumber(_ node: SchemaNode, _ value: JSONValue, _ path: [PathComponent])
        -> HCProtocolError?
    {
        switch value {
        case .int(let number):
            if let minimum = node.minimum, number < minimum { return error("minimum", path) }
            if let maximum = node.maximum, number > maximum { return error("maximum", path) }
        case .unrepresentableNumber(let number):
            // Beyond Int64 an integer is below every minimum or above every maximum we can express.
            // A float with bounds fails conservatively (every protocol number is typed integer first).
            if node.minimum != nil, number.isNegative || !number.isInteger { return error("minimum", path) }
            if node.maximum != nil, !number.isNegative || !number.isInteger { return error("maximum", path) }
        default: break
        }
        return nil
    }

    private func checkString(_ node: SchemaNode, _ value: JSONValue, _ path: [PathComponent])
        -> HCProtocolError?
    {
        guard case .string(let text) = value else { return nil }
        if node.minLength != nil || node.maxLength != nil {
            let length = text.unicodeScalars.count  // JSON Schema counts code points
            if let minimum = node.minLength, length < minimum { return error("minLength", path) }
            if let maximum = node.maxLength, length > maximum { return error("maxLength", path) }
        }
        if let regex = node.pattern {
            // Whole-string match: anchored at the start, and the match must cover every UTF-16 unit, so
            // ICU's `$` matching before a final \r, U+0085 or U+2028 can't pass a prefix.
            let units = text.utf16.count
            let match = regex.firstMatch(
                in: text, options: .anchored, range: NSRange(location: 0, length: units))
            if match?.range.location != 0 || match?.range.length != units { return error("pattern", path) }
        }
        return nil
    }

    private func checkArray(_ node: SchemaNode, _ value: JSONValue, _ path: inout [PathComponent])
        -> HCProtocolError?
    {
        guard case .array(let items) = value else { return nil }
        if let minimum = node.minItems, items.count < minimum { return error("minItems", path) }
        if let maximum = node.maxItems, items.count > maximum { return error("maxItems", path) }
        // Items first: a cheap per-item failure ends a huge hostile array before the uniqueness pass.
        if let schema = node.items {
            for (index, item) in items.enumerated() {
                path.append(.index(index))
                defer { path.removeLast() }
                if let failure = check(schema, item, &path) { return failure }
            }
        }
        if node.uniqueItems, !Self.allUnique(items) { return error("uniqueItems", path) }
        return nil
    }

    /// O(n): JSON equality is canonical-bytes equality (sorted keys, code point strings, exact ints).
    /// An unrepresentable number has no canonical form and equals nothing, so it never duplicates.
    static func allUnique(_ items: [JSONValue]) -> Bool {
        var seen = Set<Data>(minimumCapacity: items.count)
        for item in items {
            guard let bytes = try? CanonicalJSON.write(item) else { continue }
            if !seen.insert(bytes).inserted { return false }
        }
        return true
    }

    private func checkObject(_ node: SchemaNode, _ value: JSONValue, _ path: inout [PathComponent])
        -> HCProtocolError?
    {
        guard case .object(let object) = value else { return nil }
        for name in node.required where object[name] == nil { return error("required", path) }
        if node.closed {
            for member in object.members
            where !node.properties.contains(where: { $0.name.utf8.elementsEqual(member.key.utf8) }) {
                return error("additionalProperties", path)
            }
        }
        for property in node.properties {
            guard let child = object[property.name] else { continue }
            path.append(.key(property.name))
            defer { path.removeLast() }
            if let failure = check(property.schema, child, &path) { return failure }
        }
        return nil
    }

    private func checkApplicators(_ node: SchemaNode, _ value: JSONValue, _ path: inout [PathComponent])
        -> HCProtocolError?
    {
        if let key = node.ref {
            guard let target = registry[key] else { return error("$ref", path) }
            if let failure = check(target, value, &path) { return failure }
        }
        for schema in node.allOf {
            if let failure = check(schema, value, &path) { return failure }
        }
        if !node.anyOf.isEmpty, !node.anyOf.contains(where: { isValid($0, value, &path) }) {
            return error("anyOf", path)
        }
        if !node.oneOf.isEmpty, node.oneOf.count(where: { isValid($0, value, &path) }) != 1 {
            return error("oneOf", path)
        }
        if let negated = node.not, isValid(negated, value, &path) { return error("not", path) }
        if let condition = node.ifSchema {
            let branch = isValid(condition, value, &path) ? node.thenSchema : node.elseSchema
            if let branch, let failure = check(branch, value, &path) { return failure }
        }
        return nil
    }
}
