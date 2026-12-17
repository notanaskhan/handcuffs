import Darwin
import Foundation
import HCProtocol
import Synchronization
import Testing

@testable import HCBridge

/// Repo paths from this file's location (app/Tests/HCTicketTests/TicketSupport.swift), not the cwd.
enum TicketRepo {
    static let root = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    static let golden = root.appendingPathComponent("protocol/fixtures/tickets/golden.json")
    static let sources = root.appendingPathComponent("app/Sources")

    static func read(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }

    static func swiftFiles(in directory: URL) throws -> [URL] {
        let names = try FileManager.default.subpathsOfDirectory(atPath: directory.path)
        return names.filter { $0.hasSuffix(".swift") }.sorted().map { directory.appendingPathComponent($0) }
    }
}

/// The cross-language golden (tools/gen_ticket_golden.py), read with the protocol's strict parser.
struct Golden {
    struct Case {
        let name: String
        let value: JSONValue
        let canonicalHex: String
        let mac: String
    }

    struct Message {
        let name: String
        let line: Data
        let macInputHex: String
        let valid: Bool
    }

    let key: String
    let cases: [Case]
    let messages: [Message]

    static func load() throws -> Golden {
        let root = try StrictJSON.parse(Data(contentsOf: TicketRepo.golden))
        guard case .object(let top) = root, case .string(let key)? = top["key"],
            case .array(let cases)? = top["canonical"], case .array(let messages)? = top["messages"]
        else { throw GoldenError.shape }
        return Golden(
            key: key, cases: try cases.map(Self.golden(case:)),
            messages: try messages.map(Self.golden(message:)))
    }

    private static func golden(case item: JSONValue) throws -> Case {
        guard case .object(let o) = item, case .string(let name)? = o["name"], let value = o["value"],
            case .string(let hex)? = o["canonical_hex"], case .string(let mac)? = o["mac"]
        else { throw GoldenError.shape }
        return Case(name: name, value: value, canonicalHex: hex, mac: mac)
    }

    private static func golden(message item: JSONValue) throws -> Message {
        guard case .object(let o) = item, case .string(let name)? = o["name"], let message = o["message"],
            case .string(let hex)? = o["mac_input_hex"], case .bool(let valid)? = o["valid"]
        else { throw GoldenError.shape }
        var line = try CanonicalJSON.write(message)
        line.append(0x0A)
        return Message(name: name, line: line, macInputHex: hex, valid: valid)
    }

    func message(_ name: String) throws -> HCMessage {
        let found = try #require(messages.first { $0.name == name })
        return try HCMessage.decode(line: found.line)
    }
}

enum GoldenError: Error { case shape }

func hex(_ data: some Sequence<UInt8>) -> String {
    data.map { String(format: "%02x", $0) }.joined()
}

func secret(_ value: String) -> RedactedSecret {
    RedactedSecret(value)
}

/// A key source the test can switch, like `Bridge.ticketKey()` across a reconnect.
final class KeyBox: Sendable {
    private let key: Mutex<RedactedSecret?>

    init(_ value: String?) {
        key = Mutex(value.map(RedactedSecret.init))
    }

    func set(_ value: String?) {
        key.withLock { $0 = value.map(RedactedSecret.init) }
    }

    func get() -> RedactedSecret? {
        key.withLock { $0 }
    }
}

/// A real Bridge over a socketpair; the test plays the brain and answers hello with `hello_ok(key)`.
func connectedBridge(key: String) async throws -> (Bridge, Int32) {
    var fds: [Int32] = [0, 0]
    #expect(socketpair(AF_UNIX, SOCK_STREAM, 0, &fds) == 0)
    var options = BridgeOptions(
        expectedPID: getpid(), token: try SessionToken(validating: String(repeating: "ab", count: 32)),
        clock: ContinuousBridgeClock(), callbackQueue: DispatchQueue(label: "hc.ticket.tests"),
        onMessage: { _ in }, onPeerLost: { _ in })
    options.parentPID = { getpid() }
    options.heartbeatInterval = .seconds(3600)
    let bridge = Bridge(connectedFD: fds[0], options: options)
    let peer = fds[1]
    async let started: Void = bridge.start()
    _ = await Task.detached { readLine(peer) }.value
    let okURL = TicketRepo.root.appendingPathComponent("protocol/fixtures/valid/hello_ok.json")
    let reply =
        try TicketRepo.read(okURL).trimmingCharacters(in: .whitespacesAndNewlines)
        .replacingOccurrences(of: String(repeating: "fedcba9876543210", count: 4), with: key) + "\n"
    _ = reply.utf8CString.withUnsafeBufferPointer { write(peer, $0.baseAddress, $0.count - 1) }
    try await started
    return (bridge, peer)
}

private func readLine(_ fd: Int32) -> Data {
    var out = Data()
    var byte: UInt8 = 0
    while read(fd, &byte, 1) == 1 {
        out.append(byte)
        if byte == 0x0A { break }
    }
    return out
}
