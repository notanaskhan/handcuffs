import Darwin
import Foundation
import Testing

@testable import HCBridge

/// Anchors `Bundle(for:)` to the test bundle, which sits in the build products directory.
private final class ProductsAnchor {}

@Suite struct SessionTokenTests {
    @Test func missingTokenIsUnsetAnywayAndFails() {
        var unset: [String] = []
        #expect(throws: BridgeError.missingToken) {
            try SessionToken.take(environment: [:], unset: { unset.append($0) })
        }
        #expect(unset == ["HC_SESSION_TOKEN"])
    }

    @Test(arguments: [
        "", "abc", String(repeating: "A", count: 64), String(repeating: "g", count: 64),
        String(repeating: "a", count: 63), String(repeating: "a", count: 65),
        String(repeating: "é", count: 32),
    ])
    func badTokenIsUnsetAnywayAndFails(value: String) {
        var unset: [String] = []
        #expect(throws: BridgeError.badToken) {
            try SessionToken.take(environment: ["HC_SESSION_TOKEN": value], unset: { unset.append($0) })
        }
        #expect(unset == ["HC_SESSION_TOKEN"])
    }

    @Test func validTokenIsTaken() throws {
        var unset: [String] = []
        let token = try SessionToken.take(
            environment: ["HC_SESSION_TOKEN": Fixture.tokenValue], unset: { unset.append($0) })
        #expect(token.secret.withValue { $0 } == Fixture.tokenValue)
        #expect(unset == ["HC_SESSION_TOKEN"])
    }

    @Test func realTakeRemovesTheVariable() throws {
        setenv("HC_SESSION_TOKEN", Fixture.tokenValue, 1)
        let token = try SessionToken.take()
        #expect(getenv("HC_SESSION_TOKEN") == nil)
        #expect(token == Fixture.token)
    }

    @Test func descriptionAndDumpRedactTheToken() {
        var dumped = ""
        dump(Fixture.token, to: &dumped)
        let texts = [
            String(describing: Fixture.token), String(reflecting: Fixture.token), dumped,
            "\(Fixture.token.secret)", String(reflecting: Fixture.token.secret),
        ]
        for text in texts {
            #expect(!text.contains(Fixture.tokenValue))
        }
    }

    // MARK: - hc-client stub

    static func clientBinary() throws -> URL {
        let products = Bundle(for: ProductsAnchor.self).bundleURL.deletingLastPathComponent()
        let candidates = [
            products.appendingPathComponent("hc-client"),
            Fixture.repo.appendingPathComponent("app/.build/debug/hc-client"),
        ]
        guard let found = candidates.first(where: { FileManager.default.isExecutableFile(atPath: $0.path) })
        else {
            Issue.record("hc-client binary not found in build products: \(candidates.map(\.path))")
            throw TestTimeout()
        }
        return found
    }

    static func runClient(environment: [String: String]) throws -> (status: Int32, stderr: String) {
        let process = Process()
        process.executableURL = try clientBinary()
        process.environment = environment
        let errors = Pipe()
        process.standardError = errors
        process.standardOutput = FileHandle.nullDevice
        try process.run()
        process.waitUntilExit()
        let text = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        return (process.terminationStatus, text)
    }

    @Test func clientWithoutTokenExits2() throws {
        let result = try Self.runClient(environment: [:])
        #expect(result.status == 2)
        #expect(
            result.stderr
                == "handcuffs client: HC_SESSION_TOKEN is missing; the brain must start the client\n")
    }

    @Test func clientWithBadTokenExits2WithoutEchoingIt() throws {
        let bad = String(repeating: "Z", count: 64)
        let result = try Self.runClient(environment: ["HC_SESSION_TOKEN": bad])
        #expect(result.status == 2)
        #expect(result.stderr == HCClient.badTokenText)
        #expect(!result.stderr.contains(bad))
    }
}
