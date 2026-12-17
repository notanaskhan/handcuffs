import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// Security review LOWs: stuck modifiers, the 64-entry cap, the key range.
extension HCInputTests {
    /// cmd↑ fails twice (it stays down in the app), so k12 must not go out as Cmd+Q.
    @Test func stuckModifierBlocksKeyAndButtonDownsToThatPid() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.sink.fail(.init(.modifier(.command), down: false), times: 2)
        #expect(rig.ledger.up(.modifier(.command), pid: pidA, agent: agent) == .failed)
        #expect(rig.ledger.up(.modifier(.command), pid: pidA, agent: agent) == .failed)
        let before = rig.sink.attempts
        #expect(rig.ledger.down(.key(12), pid: pidA, agent: agent) == .stuck)
        #expect(
            rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 1, y: 1)) == .stuck)
        #expect(rig.sink.attempts == before)
        #expect(rig.ledger.held.map(\.input) == [.modifier(.command)])
        // Another modifier, or another pid, is not blocked.
        #expect(rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.down(.key(12), pid: pidB, agent: agent) == .posted)
        #expect(rig.sink.events.last.map(spell) == "k12↓{}@5151")
    }

    @Test func failedModifierDownIsStuckToo() {
        let rig = LedgerRig()
        rig.sink.fail(.init(.modifier(.shift), down: true))
        #expect(rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent) == .failed)
        #expect(rig.ledger.down(.key(0), pid: pidA, agent: agent) == .stuck)
        #expect(rig.sink.attempts == 1)
    }

    @Test func aSuccessfulPostForTheModifierClearsStuck() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.sink.fail(.init(.modifier(.command), down: false))
        #expect(rig.ledger.up(.modifier(.command), pid: pidA, agent: agent) == .failed)
        #expect(rig.ledger.down(.key(12), pid: pidA, agent: agent) == .stuck)
        #expect(rig.ledger.up(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.down(.key(12), pid: pidA, agent: agent) == .posted)
        #expect(rig.sink.events.last.map(spell) == "k12↓{}@4242")

        rig.sink.fail(.init(.modifier(.option), down: true))
        rig.ledger.down(.modifier(.option), pid: pidA, agent: agent)
        #expect(rig.ledger.down(.modifier(.option), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.down(.key(13), pid: pidA, agent: agent) == .posted)
    }

    @Test func aStuckNonModifierDoesNotBlock() {
        let rig = LedgerRig()
        rig.sink.fail(.init(.key(3), down: true))
        #expect(rig.ledger.down(.key(3), pid: pidA, agent: agent) == .failed)
        #expect(rig.ledger.down(.key(4), pid: pidA, agent: agent) == .posted)
    }

    @Test func theLedgerHoldsAtMost64Entries() {
        let rig = LedgerRig()
        for index in 0..<64 {
            #expect(
                rig.ledger.down(.key(UInt16(index % 50)), pid: Int32(index / 50 + 1), agent: agent) == .posted
            )
        }
        #expect(rig.ledger.held.count == HeldLedger.capacity)
        let before = rig.sink.attempts
        #expect(rig.ledger.down(.key(60 + 10), pid: pidA, agent: agent) == .full)
        #expect(rig.ledger.down(.modifier(.command), pid: 1, agent: agent) == .full)
        // `.full` is only for capacity: a malformed input is still `.invalid`.
        #expect(rig.ledger.down(.key(200), pid: pidA, agent: agent) == .invalid)
        #expect(rig.sink.attempts == before)
        // A repeat down of something already held is not a new entry.
        #expect(rig.ledger.down(.key(0), pid: 1, agent: agent) == .posted)
        #expect(rig.ledger.held.count == 64)
        rig.ledger.up(.key(0), pid: 1, agent: agent)
        #expect(rig.ledger.down(.key(70), pid: pidA, agent: agent) == .posted)
    }

    @Test func keysAreLimitedTo0Through127WithoutModifierCodes() {
        let rig = LedgerRig()
        for code: UInt16 in [128, 200, 0xFFFF] + Array(54...63) {
            #expect(rig.ledger.down(.key(code), pid: pidA, agent: agent) == .invalid)
            #expect(rig.ledger.up(.key(code), pid: pidA, agent: agent) == .invalid)
        }
        #expect(rig.sink.attempts == 0)
        for code: UInt16 in [0, 53, 64, 127] {
            #expect(rig.ledger.down(.key(code), pid: pidA, agent: agent) == .posted)
        }
    }

    /// Security re-check LOW: a button with no point is refused before anything is recorded.
    @Test func buttonDownWithoutAPointIsInvalidAndNotRecorded() {
        let rig = LedgerRig()
        for button: MouseButton in [.left, .right, .other(3)] {
            #expect(rig.ledger.down(.button(button), pid: pidA, agent: agent) == .invalid)
            #expect(rig.ledger.up(.button(button), pid: pidA, agent: agent) == .invalid)
        }
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.sink.attempts == 0)
        // A held button's up needs no point: the recorded one is used.
        rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 3, y: 4))
        #expect(rig.ledger.up(.button(.left), pid: pidA, agent: agent) == .posted)
        #expect(rig.sink.events.map(spell) == ["left↓{}@4242 at 3,4", "left↑{}@4242 at 3,4"])
    }
}
