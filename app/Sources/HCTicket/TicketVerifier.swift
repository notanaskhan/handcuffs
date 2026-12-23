import CryptoKit
import Foundation
import HCBridge
import HCProtocol

/// Checks the gate ticket on `act` and `bring_forward` (F037, ADR 0009). The MAC is recomputed from the
/// decoded message with the current session's key, read from the bridge on every call, so a ticket from an
/// earlier session fails after a reconnect. Comparison is CryptoKit's constant-time
/// `HMAC.isValidAuthenticationCode`, over bytes: never `String ==`, which treats NFC and NFD as equal.
/// Any missing, malformed or wrong ticket or key is `.badTicket`. F049 calls this before acting.
public struct TicketVerifier: Sendable, CustomStringConvertible, CustomDebugStringConvertible {
    private let keySource: @Sendable () -> RedactedSecret?

    /// Production: the key from this bridge's `hello_ok` (nil before hello and after close).
    public init(bridge: Bridge) {
        keySource = { bridge.ticketKey() }
    }

    /// Tests and wiring: any source of the current session key.
    public init(keySource: @escaping @Sendable () -> RedactedSecret?) {
        self.keySource = keySource
    }

    public func verify(_ message: HCMessage) -> RefusalReason? {
        guard let ticket = Self.ticket(of: message), let mac = TicketHex.bytes(ticket),
            let keyBytes = keySource()?.withValue({ TicketHex.bytes($0) }),
            let input = try? TicketMAC.input(message)
        else { return .badTicket }
        let valid = HMAC<SHA256>.isValidAuthenticationCode(
            mac, authenticating: input, using: SymmetricKey(data: keyBytes))
        return valid ? nil : .badTicket
    }

    private static func ticket(of message: HCMessage) -> String? {
        switch message.body {
        case .act(let body): body.ticket
        case .bringForward(let body): body.ticket
        case .input(let body): body.ticket  // vision-core v1.15
        default: nil
        }
    }

    public var description: String { "TicketVerifier" }
    public var debugDescription: String { description }
}

/// The bytes the MAC covers: canonical `{"v":1,"type","agent","body": body without "ticket"}`.
public enum TicketMAC {
    public static let version: Int64 = 1
    /// The body member left out of the MAC (the ticket itself), matched by bytes.
    private static let secretField = Array("ticket".utf8)

    private static func covered(_ name: String) -> Bool {
        Array(name.utf8) != secretField
    }

    public static func input(_ message: HCMessage) throws(HCProtocolError) -> Data {
        var line = try message.encodeCanonical()
        if line.last == 0x0A { line.removeLast() }
        guard case .object(let top) = try StrictJSON.parse(line), case .object(let body)? = top["body"],
            let stripped = JSONObject(
                body.members.filter { covered($0.key) }.map { ($0.key, $0.value) }),
            let outer = JSONObject([
                ("v", .int(version)), ("type", .string(message.type.rawValue)),
                ("agent", .string(message.agent)),
                ("body", .object(stripped)),
            ])
        else { throw HCProtocolError(stage: .model, keyword: "ticket") }
        return try CanonicalJSON.write(.object(outer))
    }
}

/// Exactly 64 lowercase hex digits → 32 bytes; anything else is nil.
public enum TicketHex {
    public static func bytes(_ text: String) -> [UInt8]? {
        let digits = Array(text.utf8)
        guard digits.count == 64 else { return nil }
        var out: [UInt8] = []
        out.reserveCapacity(32)
        var index = 0
        while index < 64 {
            guard let high = value(digits[index]), let low = value(digits[index + 1]) else { return nil }
            out.append(high << 4 | low)
            index += 2
        }
        return out
    }

    private static func value(_ digit: UInt8) -> UInt8? {
        switch digit {
        case 0x30...0x39: digit - 0x30
        case 0x61...0x66: digit - 0x61 + 10
        default: nil
        }
    }
}
