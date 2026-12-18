import Darwin
import Foundation
import Testing

@testable import HCBridge

/// Anchors `Bundle(for:)` to the test bundle, which sits in the build products directory.
private final class ProductsAnchor {}

/// Serialized: `realTakeRemovesTheVariable` calls setenv/unsetenv, which must not race the `Process`
/// launches in the hc-client tests.
@Suite(.serialized) struct SessionTokenTests {
    static let variable = "HC_SESSION_TOKEN_FD"

    /// A pipe holding `contents`. Returns the read end; the write end is closed unless `keepWriter`.
    static func tokenPipe(_ contents: String, keepWriter: Bool = false) -> (read: Int32, write: Int32) {
        var fds: [Int32] = [0, 0]
        precondition(pipe(&fds) == 0)
        _ = fcntl(fds[1], F_SETNOSIGPIPE, 1)  // a write after the reader closed returns EPIPE
        let bytes = Array(contents.utf8)
        precondition(bytes.isEmpty || Darwin.write(fds[1], bytes, bytes.count) == bytes.count)
        if !keepWriter { Darwin.close(fds[1]) }
        return (fds[0], fds[1])
    }

    static func take(_ environment: [String: String]) -> (Result<SessionToken, BridgeError>, [String]) {
        var unset: [String] = []
        do throws(BridgeError) {
            let token = try SessionToken.take(environment: environment, unset: { unset.append($0) })
            return (.success(token), unset)
        } catch {
            return (.failure(error), unset)
        }
    }

    @Test(arguments: [Fixture.tokenValue, Fixture.tokenValue + "\n"])
    func validTokenIsReadFromTheFD(contents: String) throws {
        let fds = Self.tokenPipe(contents)
        let (result, unset) = Self.take([Self.variable: "\(fds.read)"])
        #expect(try result.get() == Fixture.token)
        #expect(unset == [Self.variable])
    }

    @Test func missingVariableFailsAndTheOldTokenVariableIsIgnored() {
        let (result, unset) = Self.take(["HC_SESSION_TOKEN": Fixture.tokenValue])
        #expect(result.failure == .missingToken)
        #expect(unset == [Self.variable])
    }

    @Test(arguments: ["", "abc", "-1", "+5", "0", "1", "2", "3x", "99999999999", " 7"])
    func invalidFDNumberFails(value: String) {
        let (result, unset) = Self.take([Self.variable: value])
        #expect(result.failure == .badTokenFD)
        #expect(unset == [Self.variable])
    }

    @Test func unreadableFDFails() {
        // An fd that is open but can't be read (a pipe's write end: read gives EBADF). Never a closed
        // number, which a parallel test may have reused.
        let fds = Self.tokenPipe(Fixture.tokenValue, keepWriter: true)
        defer { Darwin.close(fds.read) }
        let (result, unset) = Self.take([Self.variable: "\(fds.write)"])
        #expect(result.failure == .badTokenFD)
        #expect(unset == [Self.variable])
    }

    @Test(arguments: [
        "", "abc", String(repeating: "a", count: 63), String(repeating: "a", count: 65),
        String(repeating: "A", count: 64), String(repeating: "g", count: 64),
        String(repeating: "é", count: 32),
        Fixture.tokenValue + "\r", "\n" + Fixture.tokenValue,
    ])
    func badTokenContentsFail(contents: String) {
        let fds = Self.tokenPipe(contents)
        let (result, unset) = Self.take([Self.variable: "\(fds.read)"])
        #expect(result.failure == .badToken)
        #expect(unset == [Self.variable])
    }

    @Test func fdIsClosedAfterReading() {
        // 65 bytes, so the read stops without needing EOF; the writer stays open to probe the reader.
        let fds = Self.tokenPipe(Fixture.tokenValue + "\n", keepWriter: true)
        defer { Darwin.close(fds.write) }
        let (result, written, code) = spawnGate.withLock { _ in
            let (result, _) = Self.take([Self.variable: "\(fds.read)"])
            let probe: [UInt8] = [0x61]
            let written = Darwin.write(fds.write, probe, 1)
            return (result, written, errno)
        }
        #expect(result.failure == nil)
        #expect(written == -1)
        #expect(code == EPIPE)  // no reader left: take closed it
    }

    @Test func fdIsClosedAfterABadToken() {
        let fds = Self.tokenPipe(String(repeating: "Z", count: 65), keepWriter: true)
        defer { Darwin.close(fds.write) }
        let (result, written, code) = spawnGate.withLock { _ in
            let (result, _) = Self.take([Self.variable: "\(fds.read)"])
            let probe: [UInt8] = [0x61]
            let written = Darwin.write(fds.write, probe, 1)
            return (result, written, errno)
        }
        #expect(result.failure == .badToken)
        #expect(written == -1)
        #expect(code == EPIPE)
    }

    @Test func realTakeRemovesTheVariable() throws {
        let fds = Self.tokenPipe(Fixture.tokenValue)
        setenv(Self.variable, "\(fds.read)", 1)
        let token = try SessionToken.take()
        #expect(getenv(Self.variable) == nil)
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
        // F069: a real client in a test never opens a window.
        process.environment = environment.merging(["HC_OVERLAY": "off"]) { mine, _ in mine }
        let errors = Pipe()
        process.standardError = errors
        process.standardOutput = FileHandle.nullDevice
        try spawnGate.withLock { _ in try process.run() }
        process.waitUntilExit()
        let text = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        return (process.terminationStatus, text)
    }

    @Test func clientWithoutTokenFDExits2() throws {
        let result = try Self.runClient(environment: ["HC_SESSION_TOKEN": Fixture.tokenValue])
        #expect(result.status == 2)
        #expect(
            result.stderr
                == "handcuffs client: HC_SESSION_TOKEN_FD is missing; the brain must start the client\n")
        #expect(!result.stderr.contains(Fixture.tokenValue))
    }

    @Test(arguments: ["abc", "999"])  // not a number; a number that isn't open in the child
    func clientWithBadTokenFDExits2(value: String) throws {
        let result = try Self.runClient(environment: [Self.variable: value])
        #expect(result.status == 2)
        #expect(result.stderr == HCClient.badTokenText)
    }
}

extension Result {
    var failure: Failure? {
        if case .failure(let error) = self { return error }
        return nil
    }
}
