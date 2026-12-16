import Foundation
import Testing

@testable import HCProtocol

/// A peer can send a ~4 MiB array of distinct items. `items` is checked before `uniqueItems`, and
/// uniqueness is O(n), so decode rejects these early and in linear time (security review, F003).
/// Timing checks are load-robust: N vs 4N must scale linearly (ratio < 8; quadratic is ~16), plus a
/// generous absolute backstop. No tight wall-clock budget.
@Suite struct LargeArrayTests {
    static let backstop = Duration.seconds(5)

    static func ints(_ count: Int) -> JSONValue { .array((0..<count).map { .int(Int64($0)) }) }
    static func strings(_ count: Int) -> JSONValue { .array((0..<count).map { .string("t\($0)") }) }

    /// Best of three runs, so a scheduler hiccup in one run doesn't decide the ratio.
    static func fastest(_ body: () -> Void) -> Duration {
        let clock = ContinuousClock()
        return (0..<3).map { _ in clock.measure(body) }.min()!
    }

    static func expectLinear(
        _ small: Duration, _ large: Duration, sourceLocation: SourceLocation = #_sourceLocation
    ) {
        let ratio = large / max(small, .microseconds(1))
        #expect(ratio < 8, "N: \(small), 4N: \(large), ratio \(ratio)", sourceLocation: sourceLocation)
        #expect(large < backstop, "4N took \(large)", sourceLocation: sourceLocation)
    }

    func helloLine(_ path: [String], _ array: JSONValue) throws -> Data {
        try fixtureLine("hello", setting: path, to: array) + Data(json: "\n")
    }

    @Test(arguments: [
        (["body", "types"], "type"), (["body", "capabilities"], "type"),
        (["body", "types"], "enum"), (["body", "capabilities"], "enum"),
    ])
    func largeDistinctArrayIsRejectedEarlyAndLinearly(_ path: [String], _ keyword: String) throws {
        let make = keyword == "type" ? Self.ints : Self.strings
        let small = try helloLine(path, make(100_000))
        let large = try helloLine(path, make(400_000))
        #expect(large.count <= HCMessage.defaultMaxBytes)
        // jsonschema reports the first item's type/enum error at this pointer (and no uniqueItems error).
        let expected = HCProtocolError(
            stage: .schema, pointer: "/" + path.joined(separator: "/") + "/0", keyword: keyword)
        #expect(schemaError { _ = try HCMessage.decode(line: large) } == expected)
        let smallTime = Self.fastest { _ = try? HCMessage.decode(line: small) }
        let largeTime = Self.fastest { _ = try? HCMessage.decode(line: large) }
        Self.expectLinear(smallTime, largeTime)
    }

    @Test(arguments: ["type", "enum"])
    func largeDistinctElementFlagsAreRejectedEarlyAndLinearly(_ keyword: String) throws {
        let url = Repo.fixtures.appendingPathComponent("valid/observation.json")
        guard case .object(let root) = try StrictJSON.parse(Repo.data(url)),
            case .object(let body)? = root["body"],
            case .array(let elements)? = body["elements"]
        else { return #expect(Bool(false)) }
        func line(_ count: Int) throws -> Data {
            let flags = keyword == "type" ? Self.ints(count) : Self.strings(count)
            let flagged = replacing(elements[0], ["flags"], with: flags)
            return try CanonicalJSON.write(
                replacing(.object(root), ["body", "elements"], with: .array([flagged])))
        }
        let small = try line(100_000)
        let large = try line(400_000)
        let expected = HCProtocolError(stage: .schema, pointer: "/body/elements/0/flags/0", keyword: keyword)
        #expect(schemaError { _ = try HCMessage.decode(line: large) } == expected)
        let smallTime = Self.fastest { _ = try? HCMessage.decode(line: small) }
        let largeTime = Self.fastest { _ = try? HCMessage.decode(line: large) }
        Self.expectLinear(smallTime, largeTime)
    }

    @Test func uniqueItemsIsLinear() throws {
        let validator = try SchemaValidatorTests().mini("\"uniqueItems\":true")
        let key = "https://t.local/m.json#"
        let small = Self.strings(50_000)
        let large = Self.strings(200_000)
        #expect(validator.firstError(large, against: key) == nil)
        let smallTime = Self.fastest { _ = validator.firstError(small, against: key) }
        let largeTime = Self.fastest { _ = validator.firstError(large, against: key) }
        Self.expectLinear(smallTime, largeTime)
        let duplicated = JSONValue.array([
            .int(1), .string("x"), .object(JSONObject([("a", .int(1))])!), .int(1),
        ])
        #expect(validator.firstError(duplicated, against: key)?.keyword == "uniqueItems")
    }
}
