import Foundation
import Testing

@testable import HCProtocol

/// Replaces the value at `path` (object keys only) in a parsed fixture.
func replacing(_ value: JSONValue, _ path: ArraySlice<String>, with new: JSONValue) -> JSONValue {
    guard let key = path.first, case .object(let object) = value else { return new }
    let pairs = object.members.map { member in
        (member.key, member.key == key ? replacing(member.value, path.dropFirst(), with: new) : member.value)
    }
    return .object(JSONObject(pairs)!)
}

func fixtureLine(_ name: String, setting path: [String], to new: JSONValue) throws -> Data {
    let url = Repo.fixtures.appendingPathComponent("valid/\(name).json")
    let value = replacing(try StrictJSON.parse(Repo.data(url)), path[...], with: new)
    return try CanonicalJSON.write(value)
}

func schemaError(_ body: () throws -> Void) -> HCProtocolError? {
    do { try body() } catch let error as HCProtocolError { return error } catch { return nil }
    return nil
}

@Suite struct SchemaValidatorTests {
    static let dialect = "\"$schema\":\"https://json-schema.org/draft/2020-12/schema\""

    func mini(_ body: String) throws -> SchemaValidator {
        let document = try StrictJSON.parse(
            Data(json: "{\(Self.dialect),\"$id\":\"https://t.local/m.json\",\(body)}"))
        return SchemaValidator(registry: try SchemaCompiler.compile([document]))
    }

    func check(_ validator: SchemaValidator, _ json: String) throws -> HCProtocolError? {
        validator.firstError(try StrictJSON.parse(Data(json: json)), against: "https://t.local/m.json#")
    }

    @Test func everyBundledSchemaLoads() throws {
        let schema = try HCSchema.shared()
        #expect(schema.validator.registry.count > 40)
        _ = try HCSchema.load(directory: Repo.schema)
    }

    @Test(arguments: ["format", "minProperties", "patternProperties", "$anchor"])
    func unknownKeywordIsALoadError(_ keyword: String) throws {
        let document = try StrictJSON.parse(
            Data(
                json:
                    "{\(Self.dialect),\"$id\":\"https://t.local/m.json\",\"type\":\"object\",\"\(keyword)\":1}"
            ))
        #expect(
            throws: HCSchemaLoadError(
                document: "https://t.local/m.json", reason: "unsupported keyword \(keyword)")
        ) {
            try SchemaCompiler.compile([document])
        }
    }

    @Test func plantedKeywordInTheRealSchemaFailsTheLoad() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("hc-schema-\(UUID())")
        defer { try? FileManager.default.removeItem(at: directory) }
        try FileManager.default.copyItem(at: Repo.schema, to: directory)
        let defs = directory.appendingPathComponent("defs.schema.json")
        let text = String(decoding: try Data(contentsOf: defs), as: UTF8.self)
            .replacingOccurrences(of: "\"maxLength\": 255", with: "\"maxLength\": 255, \"format\": \"x\"")
        try Data(json: text).write(to: defs)
        #expect(throws: HCSchemaLoadError.self) { try HCSchema.load(directory: directory) }
    }

    @Test func unresolvedRefIsALoadError() throws {
        let document = try StrictJSON.parse(
            Data(json: "{\(Self.dialect),\"$id\":\"https://t.local/m.json\",\"$ref\":\"#/$defs/nope\"}"))
        #expect(throws: HCSchemaLoadError.self) { try SchemaCompiler.compile([document]) }
    }

    @Test func constDistinguishesOneFromTrue() throws {
        let validator = try mini("\"const\":1")
        #expect(try check(validator, "1") == nil)
        #expect(try check(validator, "true")?.keyword == "const")
        let enumeration = try mini("\"enum\":[true]")
        #expect(try check(enumeration, "1")?.keyword == "enum")
    }

    @Test func uniqueItemsComparesObjectsIgnoringKeyOrder() throws {
        let validator = try mini("\"uniqueItems\":true")
        #expect(try check(validator, #"[{"a":1,"b":2},{"b":2,"a":1}]"#)?.keyword == "uniqueItems")
        #expect(try check(validator, "[1,true,\"1\",null,0,false]") == nil)
        #expect(try check(validator, "[[1,2],[2,1]]") == nil)
    }

    @Test func ifThenElse() throws {
        let validator = try mini(
            #""if":{"properties":{"k":{"const":"a"}}},"then":{"required":["t"]},"else":{"required":["e"]}"#)
        #expect(try check(validator, #"{"k":"a","t":1}"#) == nil)
        #expect(try check(validator, #"{"k":"a","e":1}"#)?.keyword == "required")
        #expect(try check(validator, #"{"k":"b","e":1}"#) == nil)
        #expect(try check(validator, #"{"k":"b","t":1}"#)?.keyword == "required")
    }

    @Test func oneOfRejectsWhenTwoBranchesMatch() throws {
        let validator = try mini(#""oneOf":[{"type":"integer"},{"minimum":0}]"#)
        #expect(try check(validator, "5")?.keyword == "oneOf")  // both match
        #expect(try check(validator, "-5") == nil)  // only the first
        #expect(try check(validator, "\"x\"") == nil)  // only the second (minimum ignores strings)
        #expect(try check(try mini(#""oneOf":[{"type":"string"},{"type":"null"}]"#), "1")?.keyword == "oneOf")
    }

    @Test func maxLengthCountsCodePoints() throws {
        let validator = try mini("\"maxLength\":2")
        #expect(try check(validator, "\"😀😀\"") == nil)  // 4 UTF-16 units, 2 code points
        #expect(try check(validator, "\"e\u{301}e\"")?.keyword == "maxLength")  // 2 characters, 3 code points
    }

    @Test(arguments: [
        "observe", "observation", "act", "act_result", "bring_forward", "bring_forward_done", "confirm_show",
        "confirm_reply",
    ])
    func actionBearingTypesRefuseTheSessionAgent(_ type: String) throws {
        let name = Repo.fixtures("valid").map(Repo.stem).first { $0 == type || $0.hasPrefix(type + "--") }!
        let line = try fixtureLine(name, setting: ["agent"], to: .string("agt_session"))
        let error = schemaError { _ = try HCMessage.decode(line: line) }
        #expect(error == HCProtocolError(stage: .schema, pointer: "/agent", keyword: "not"))
    }

    @Test(arguments: [
        (["id"], "msg_abcdefgh\r"), (["id"], "msg_abcdefgh\u{85}"), (["id"], "msg_abcdefgh\n"),
        (["agent"], "agt_x\u{2028}"), (["agent"], "agt_x\u{2029}"), (["agent"], "agt_x\r"),
        (["id"], "xmsg_abcdefgh"), (["body", "tap"], "ok\n"),
    ])
    func patternsMatchTheWholeString(_ path: [String], _ text: String) throws {
        let line = try fixtureLine("heartbeat--client", setting: path, to: .string(text))
        let error = schemaError { _ = try HCMessage.decode(line: line) }
        #expect(error?.stage == .schema)
        #expect(error?.pointer == "/" + path.joined(separator: "/"))
    }

    @Test func patternControlAccepts() throws {
        let line = try fixtureLine("heartbeat--client", setting: ["id"], to: .string("msg_abcdefgh"))
        _ = try HCMessage.decode(line: line)
    }

    @Test func unknownTypeIsReportedByTheEnvelope() throws {
        let line = try fixtureLine("heartbeat--client", setting: ["type"], to: .string("teleport"))
        #expect(
            schemaError { _ = try HCMessage.decode(line: line) }
                == .init(stage: .schema, pointer: "/type", keyword: "enum"))
        let missing = Data(json: #"{"v":1}"#)
        #expect(schemaError { _ = try HCMessage.decode(line: missing) }?.keyword == "required")
    }
}
