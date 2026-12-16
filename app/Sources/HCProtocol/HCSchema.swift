import Foundation

/// The protocol schemas bundled with the client (Sources/HCProtocol/Schema, a copy of protocol/schema).
/// Loaded once; a load failure is permanent and the client exits on it (`try HCSchema.shared()` at start).
public struct HCSchema: Sendable {
    public static let baseID = "https://handcuffs.local/protocol/v1/"

    let validator: SchemaValidator

    private static let bundled = Result { () throws(HCSchemaLoadError) -> HCSchema in
        guard let directory = Bundle.module.url(forResource: "Schema", withExtension: nil) else {
            throw HCSchemaLoadError(document: "Schema", reason: "resource directory missing")
        }
        return try load(directory: directory)
    }

    /// The bundled schemas, loaded on first use.
    public static func shared() throws(HCSchemaLoadError) -> HCSchema { try bundled.get() }

    /// Loads every `*.json` under `directory` (recursively). Fails on any unsupported keyword or bad `$ref`.
    public static func load(directory: URL) throws(HCSchemaLoadError) -> HCSchema {
        let files = FileManager.default.enumerator(at: directory, includingPropertiesForKeys: nil)
        var documents: [JSONValue] = []
        while let url = files?.nextObject() as? URL {
            guard url.pathExtension == "json" else { continue }
            guard let data = try? Data(contentsOf: url), let value = try? StrictJSON.parse(data) else {
                throw HCSchemaLoadError(
                    document: url.lastPathComponent, reason: "unreadable or not strict JSON")
            }
            documents.append(value)
        }
        return try load(documents: documents)
    }

    static func load(documents: [JSONValue]) throws(HCSchemaLoadError) -> HCSchema {
        let registry = try SchemaCompiler.compile(documents)
        guard registry["\(baseID)envelope.schema.json#"] != nil else {
            throw HCSchemaLoadError(document: "envelope.schema.json", reason: "missing")
        }
        for type in HCMessageType.allCases where registry[messageKey(type)] == nil {
            throw HCSchemaLoadError(document: "messages/\(type.rawValue).schema.json", reason: "missing")
        }
        return HCSchema(validator: SchemaValidator(registry: registry))
    }

    static func messageKey(_ type: HCMessageType) -> String {
        "\(baseID)messages/\(type.rawValue).schema.json#"
    }

    /// Envelope-only check (protocol/fixtures/envelope): strict parse, then `envelope.schema.json`.
    public static func validateEnvelope(_ data: Data) throws(HCProtocolError) {
        let value = try StrictJSON.parse(data, maxDepth: StrictJSON.defaultMaxDepth, numbers: .diagnostic)
        if let failure = try sharedForValidation().validator.firstError(value, against: envelopeKey) {
            throw failure
        }
    }

    static let envelopeKey = "\(baseID)envelope.schema.json#"

    static func sharedForValidation() throws(HCProtocolError) -> HCSchema {
        do { return try shared() } catch {
            throw HCProtocolError(stage: .schema, keyword: "schema_unavailable")
        }
    }

    /// Validates one message against `messages/<type>.schema.json`, chosen by its `type`. An unknown or
    /// missing type is reported by the envelope schema.
    func validateMessage(_ value: JSONValue) throws(HCProtocolError) -> HCMessageType {
        guard case .object(let object) = value, case .string(let name)? = object["type"],
            let type = HCMessageType.allCases.first(where: { $0.rawValue.utf8.elementsEqual(name.utf8) })
        else {
            throw validator.firstError(value, against: Self.envelopeKey)
                ?? HCProtocolError(stage: .schema, pointer: "/type", keyword: "enum")
        }
        if let failure = validator.firstError(value, against: Self.messageKey(type)) { throw failure }
        return type
    }
}
