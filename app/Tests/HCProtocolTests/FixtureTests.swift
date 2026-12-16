import Foundation
import Testing

@testable import HCProtocol

/// Golden fixtures (protocol/fixtures), enumerated from disk so a new fixture is tested automatically.
@Suite struct FixtureTests {
    static let valid = Repo.fixtures("valid")
    static let invalid = Repo.fixtures("invalid")
    static let envelopeValid = Repo.fixtures("envelope/valid")
    static let envelopeInvalid = Repo.fixtures("envelope/invalid")

    @Test func fixtureDirectoriesAreNotEmpty() {
        #expect(Self.valid.count >= 40)
        #expect(Self.invalid.count >= 40)
        #expect(Self.envelopeValid.count >= 4)
        #expect(Self.envelopeInvalid.count >= 16)
    }

    @Test(arguments: valid)
    func validFixtureRoundTripsToItsCanonicalBytes(_ url: URL) throws {
        let bytes = Repo.data(url)
        let message = try HCMessage.decode(line: bytes)
        #expect(message.type.rawValue == Repo.typeName(url))
        #expect(try message.encodeCanonical() == bytes)
    }

    @Test(arguments: invalid)
    func invalidFixtureIsRejectedByTheSchema(_ url: URL) throws {
        let value = try StrictJSON.parse(Repo.data(url), maxDepth: 64, numbers: .diagnostic)
        guard case .object(let object) = value else { throw HCProtocolError(stage: .parse, keyword: "test") }
        #expect(object["type"] == .string(Repo.typeName(url)))
        #expect {
            try HCMessage.decode(line: Repo.data(url))
        } throws: { error in
            (error as? HCProtocolError)?.stage == .schema
        }
    }

    @Test(arguments: envelopeValid)
    func validEnvelopePassesTheEnvelopeSchema(_ url: URL) throws {
        try HCSchema.validateEnvelope(Repo.data(url))
    }

    @Test(arguments: envelopeInvalid)
    func invalidEnvelopeIsRejectedByTheEnvelopeSchema(_ url: URL) {
        #expect {
            try HCSchema.validateEnvelope(Repo.data(url))
        } throws: { error in
            (error as? HCProtocolError)?.stage == .schema
        }
    }

    @Test func everySchemaFileHasASwiftTypeAndBack() throws {
        let files = try FileManager.default.contentsOfDirectory(
            atPath: Repo.schema.appendingPathComponent("messages").path)
        let schemaTypes = Set(
            files.filter { $0.hasSuffix(".schema.json") }.map {
                $0.replacingOccurrences(of: ".schema.json", with: "")
            })
        #expect(schemaTypes == Set(HCMessageType.allCases.map(\.rawValue)))
    }

    @Test func everyFixtureNamesAKnownType() {
        for url in Self.valid + Self.invalid {
            #expect(HCMessageType(rawValue: Repo.typeName(url)) != nil, "\(Repo.stem(url))")
        }
    }

    @Test func everyTypeHasAValidFixture() {
        let covered = Set(Self.valid.map(Repo.typeName))
        #expect(covered == Set(HCMessageType.allCases.map(\.rawValue)))
    }

    @Test func everyActOpHasAValidFixture() throws {
        var ops: Set<ActArgs.Op> = []
        for url in Self.valid where Repo.typeName(url) == "act" {
            if case .act(let body) = try HCMessage.decode(line: Repo.data(url)).body {
                ops.insert(body.args.op)
            }
        }
        #expect(ops == Set(ActArgs.Op.allCases))
    }
}
