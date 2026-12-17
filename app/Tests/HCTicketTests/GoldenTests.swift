import CryptoKit
import Foundation
import HCProtocol
import HCTicket
import Testing

/// F037 cross-language golden: the Swift canonical writer and HMAC reproduce Python's bytes exactly.
extension HCTicketTests {
    @Test func canonicalBytesAndMacsMatchPython() throws {
        let key = SymmetricKey(data: try #require(TicketHex.bytes(golden.key)))
        #expect(golden.cases.count >= 5)
        for item in golden.cases {
            let data = try CanonicalJSON.write(item.value)
            #expect(hex(data) == item.canonicalHex, "\(item.name)")
            #expect(hex(HMAC<SHA256>.authenticationCode(for: data, using: key)) == item.mac, "\(item.name)")
        }
    }

    @Test func macInputMatchesPythonForEveryMessage() throws {
        #expect(golden.messages.count == 3)
        for item in golden.messages {
            let message = try HCMessage.decode(line: item.line)
            #expect(hex(try TicketMAC.input(message)) == item.macInputHex, "\(item.name)")
            #expect((verifier.verify(message) == nil) == item.valid, "\(item.name)")
        }
    }

    @Test func goldenKeyIsObviouslyFake() throws {
        let bytes = try #require(TicketHex.bytes(golden.key))
        #expect(String(decoding: bytes, as: UTF8.self) == "NOT-A-REAL-KEY-handcuffs-golden!")
    }
}
