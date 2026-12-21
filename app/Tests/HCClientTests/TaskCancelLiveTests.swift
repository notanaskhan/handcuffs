import CryptoKit
import Foundation
import HCClient
import HCInput
import HCProtocol
import HCStop
import HCTicket
import Testing

@testable import HCBridge

/// F185 (ADR 0051; contract § 5.1 rows 5 and 6, Rev 2 R1): Live after a replacement, real tickets, and the stop
/// paths that still win. The ticket check is the real `TicketVerifier` over a test session key.
@Suite struct TaskCancelLiveTests {
    typealias Rig = CancelRig
    static let key = String(repeating: "5a", count: 32)

    /// The act, with a real MAC over its body (task_seq included) under `key`.
    static func signed(_ message: HCMessage) throws -> HCMessage {
        var message = message
        let input = try TicketMAC.input(message)
        let keyBytes = try #require(TicketHex.bytes(key))
        let mac = HMAC<SHA256>.authenticationCode(for: input, using: SymmetricKey(data: keyBytes))
        guard case .act(var body) = message.body else { throw Rig.RigError.noAct }
        body.ticket = mac.map { String(format: "%02x", $0) }.joined()
        message.body = .act(body)
        return message
    }

    static func verifying(_ rig: Rig) {
        let verifier = TicketVerifier(keySource: { RedactedSecret(key) })
        rig.act.fake.verifyOverride = { verifier.verify($0) }
    }

    @Test func liveContinuesAndOnlyBsTicketPasses() throws {
        let rig = Rig()
        Self.verifying(rig)
        let taskA = try Self.signed(try rig.act(seq: 1))  // minted for A before the cancel
        let taskB = try Self.signed(try rig.act(seq: 2, id: "act_rig000002"))
        rig.deliver(1)
        _ = try rig.nextAck()
        let refused = rig.answer(taskA)
        #expect(refused.status == .refused && refused.reason == .replaced)
        #expect(rig.act.sink.events.isEmpty)
        let accepted = rig.answer(taskB)  // same arm id, the next task
        #expect(accepted.status == .verified)
        #expect(!rig.act.sink.events.isEmpty)
        #expect(rig.act.arming.isLive && !rig.act.latch.isStopped)  // Live goes on (L18)
        #expect(rig.act.ledger.down(.key(0), pid: ActRig.pid, agent: Rig.agent) == .posted)  // not sealed
    }

    @Test func tamperedSeqIsBadTicket() throws {
        let rig = Rig()
        Self.verifying(rig)
        var message = try Self.signed(try rig.act(seq: 1))
        guard case .act(var body) = message.body else { throw Rig.RigError.noAct }
        body.taskSeq = 2  // past the fence, but no longer the act the brain ticketed
        message.body = .act(body)
        rig.deliver(1)
        _ = try rig.nextAck()
        #expect(rig.answer(message).reason == .badTicket)
        #expect(rig.act.sink.events.isEmpty)
    }

    @Test func latchDuringCancelWins() throws {
        let rig = Rig()
        let gate = QueueGate()
        gate.park(rig.actQueue)
        rig.deliver(1)  // queued behind the running act
        rig.sessionGuard.stop(.doubleEsc)  // the double-Esc lands meanwhile
        gate.release()
        _ = try rig.nextAck()
        #expect(rig.act.latch.isStopped && !rig.act.arming.isLive)  // Live ended (S-6 unchanged)
        #expect(rig.answer(try rig.act(seq: 2, id: "act_rig000002")).reason == .stopped)
        #expect(rig.act.ledger.down(.key(0), pid: ActRig.pid, agent: Rig.agent) == .sealed)
    }

    @Test func releaseUpFailureStopsAndBNeverStarts() throws {
        let rig = Rig()
        #expect(rig.act.ledger.down(.modifier(.command), pid: ActRig.pid, agent: Rig.agent) == .posted)
        rig.act.sink.fail(.init(.modifier(.command), down: false), times: 2)  // the up and its one retry
        rig.deliver(1)
        let ack = try rig.nextAck()
        #expect(ack.failed == 1 && ack.released == 0)
        #expect(rig.act.latch.isStopped && !rig.act.arming.isLive)  // the whole client stopped (I16)
        let next = rig.answer(try rig.act(seq: 2, id: "act_rig000002"))
        #expect(next.status == .refused && next.reason == .stopped)
    }
}
