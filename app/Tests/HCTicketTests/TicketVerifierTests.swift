import CryptoKit
import Darwin
import Foundation
import HCProtocol
import HCTicket
import Testing

@testable import HCBridge

/// F037: the client recomputes the gate ticket from the decoded message and refuses anything else.
@Suite struct HCTicketTests {
    let golden: Golden
    let verifier: TicketVerifier

    init() throws {
        golden = try Golden.load()
        let key = golden.key
        verifier = TicketVerifier(keySource: { secret(key) })
    }

    @Test func validActAndBringForwardPass() throws {
        #expect(verifier.verify(try golden.message("act-insert-nfd")) == nil)
        #expect(verifier.verify(try golden.message("bring-forward")) == nil)
    }

    @Test func nfcTextWithTheNfdTicketIsRefused() throws {
        // The NFD and NFC texts are equal as Swift Strings; only the bytes differ.
        let nfd = try golden.message("act-insert-nfd")
        let nfc = try golden.message("act-insert-nfc-with-nfd-ticket")
        #expect(verifier.verify(nfc) == .badTicket)
        guard case .act(let a) = nfd.body, case .act(let b) = nfc.body,
            case .insert(let textA, _) = a.args, case .insert(let textB, _) = b.args
        else {
            Issue.record("not inserts")
            return
        }
        #expect(textA == textB)
        #expect(!textA.utf8.elementsEqual(textB.utf8))
    }

    @Test func tamperedFieldsAreRefused() throws {
        let original = try golden.message("act-insert-nfd")
        guard case .act(let body) = original.body else {
            Issue.record("not an act")
            return
        }
        let changes: [(inout ActBody) -> Void] = [
            { $0.args = .insert(text: "other", at: .end) },
            { $0.args = .press },
            { $0.target?.fingerprint = "fp_ffffffffffffffff" },
            { $0.target?.ref = "e8" },
            { $0.app.bundleId = "com.example.Other" },
            { $0.app.pid = 4243 },
            { $0.gen += 1 },
            { $0.live = false },
            { $0.actionId = "act_other" },
            { $0.decisionId = "dec_other" },
            { $0.ticket = String(repeating: "0", count: 64) },
            { $0.ticket = String($0.ticket.dropLast()) + "X" },
        ]
        for change in changes {
            var copy = body
            change(&copy)
            var message = original
            message.body = .act(copy)
            #expect(verifier.verify(message) == .badTicket)
        }
        var otherAgent = original
        otherAgent.agent = "agt_other"
        #expect(verifier.verify(otherAgent) == .badTicket)
    }

    @Test func wrongMissingOrMalformedKeyIsRefused() throws {
        let message = try golden.message("act-insert-nfd")
        let keys: [String?] = [
            String(repeating: "01", count: 32), nil, "", golden.key.uppercased(),
            String(golden.key.dropLast(2)),
            golden.key + "00", String(golden.key.dropLast()) + "g",
        ]
        for key in keys {
            #expect(TicketVerifier(keySource: { key.map(secret) }).verify(message) == .badTicket)
        }
    }

    @Test func messagesWithoutATicketAreRefused() throws {
        #expect(verifier.verify(.heartbeat(tsNs: 1, seq: 1, tap: nil)) == .badTicket)
        let url = TicketRepo.root.appendingPathComponent("protocol/fixtures/invalid/act--missing-ticket.json")
        #expect(throws: HCProtocolError.self) {
            try HCMessage.decode(line: Data(try TicketRepo.read(url).utf8))
        }
    }

    @Test func keyIsReadForEveryVerificationSoAnOldSessionTicketFails() throws {
        let message = try golden.message("act-insert-nfd")
        let box = KeyBox(golden.key)
        let switching = TicketVerifier(keySource: { box.get() })
        #expect(switching.verify(message) == nil)
        box.set(String(repeating: "02", count: 32))  // reconnect: a new session key
        #expect(switching.verify(message) == .badTicket)
        box.set(nil)  // disconnected
        #expect(switching.verify(message) == .badTicket)
    }

    @Test func realBridgeKeyAcrossReconnect() async throws {
        let message = try golden.message("act-insert-nfd")
        let (first, peer1) = try await connectedBridge(key: golden.key)
        #expect(TicketVerifier(bridge: first).verify(message) == nil)
        first.close()
        #expect(TicketVerifier(bridge: first).verify(message) == .badTicket)  // key dropped on close
        close(peer1)
        let (second, peer2) = try await connectedBridge(key: String(repeating: "03", count: 32))
        #expect(TicketVerifier(bridge: second).verify(message) == .badTicket)
        second.close()
        close(peer2)
    }

    @Test func verifierDescriptionsCarryNoKey() {
        let shown = String(describing: verifier) + String(reflecting: verifier)
        #expect(!shown.contains(golden.key))
    }
}
