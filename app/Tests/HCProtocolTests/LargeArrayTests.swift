import Foundation
import Testing

@testable import HCProtocol

/// A peer can send a ~4 MiB array of distinct items. `items` is checked before `uniqueItems`, and
/// uniqueness is O(n), so decode rejects these fast (security review, F003).
@Suite struct LargeArrayTests {
    static let ints: JSONValue = .array((0..<450_000).map { .int(Int64($0)) })
    static let strings: JSONValue = .array((0..<350_000).map { .string("t\($0)") })

    func line(_ fixture: String, _ path: [String], _ array: JSONValue) throws -> Data {
        try fixtureLine(fixture, setting: path, to: array) + Data(json: "\n")
    }

    @Test(arguments: [
        ("hello", ["body", "types"], "type"), ("hello", ["body", "capabilities"], "type"),
        ("hello", ["body", "types"], "enum"), ("hello", ["body", "capabilities"], "enum"),
    ])
    func largeDistinctArrayIsRejectedFast(_ fixture: String, _ path: [String], _ keyword: String) throws {
        let data = try line(fixture, path, keyword == "type" ? Self.ints : Self.strings)
        #expect(data.count <= HCMessage.defaultMaxBytes)
        let start = ContinuousClock.now
        let error = schemaError { _ = try HCMessage.decode(line: data) }
        let elapsed = ContinuousClock.now - start
        // jsonschema reports the first item's type/enum error at this pointer (and no uniqueItems error).
        #expect(error == HCProtocolError(stage: .schema, pointer: "/" + path.joined(separator: "/") + "/0", keyword: keyword))
        print("large array \(keyword) rejected in \(elapsed)")
        #expect(elapsed < .milliseconds(800), "took \(elapsed)")
    }

    @Test(arguments: ["type", "enum"])
    func largeDistinctElementFlagsAreRejectedFast(_ keyword: String) throws {
        let url = Repo.fixtures.appendingPathComponent("valid/observation.json")
        guard case .object(let root) = try StrictJSON.parse(Repo.data(url)), case .object(let body)? = root["body"],
            case .array(let elements)? = body["elements"]
        else { return #expect(Bool(false)) }
        let flagged = replacing(elements[0], ["flags"], with: keyword == "type" ? Self.ints : Self.strings)
        let message = replacing(.object(root), ["body", "elements"], with: .array([flagged]))
        let data = try CanonicalJSON.write(message)
        let start = ContinuousClock.now
        let error = schemaError { _ = try HCMessage.decode(line: data) }
        let elapsed = ContinuousClock.now - start
        #expect(error == HCProtocolError(stage: .schema, pointer: "/body/elements/0/flags/0", keyword: keyword))
        print("large array \(keyword) rejected in \(elapsed)")
        #expect(elapsed < .milliseconds(800), "took \(elapsed)")
    }

    @Test func uniqueItemsIsLinearOnLargeValidLookingArrays() throws {
        let validator = try SchemaValidatorTests().mini("\"uniqueItems\":true")
        let start = ContinuousClock.now
        #expect(validator.firstError(Self.strings, against: "https://t.local/m.json#") == nil)
        let duplicated = JSONValue.array([.int(1), .string("x"), .object(JSONObject([("a", .int(1))])!), .int(1)])
        #expect(validator.firstError(duplicated, against: "https://t.local/m.json#")?.keyword == "uniqueItems")
        #expect(ContinuousClock.now - start < .milliseconds(800))
    }
}
