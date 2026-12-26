import Foundation
import HCClient
import Testing

/// fix-actions (security review HIGH): a modifier counts as the user's however long it is held; only a chord
/// modifier of ours that lost its key-up is ignored.
@Suite struct HandsTests {
    let shift: UInt16 = 56
    let command: UInt16 = 55

    @Test func aKeyOrButtonDownIsAlwaysTheUser() {
        #expect(Hands.busy(HandsState(pressed: true)) { _ in true })
        #expect(Hands.busy(HandsState(pressed: true, modifiers: [command])) { _ in true })
    }

    @Test func aModifierIsTheUsersUnlessItIsStuckByUs() {
        let state = HandsState(pressed: false, modifiers: [shift, command])
        #expect(Hands.busy(state) { _ in false })
        #expect(Hands.busy(state) { $0 == command })  // Shift is still the user's
        #expect(!Hands.busy(state) { _ in true })
        #expect(Hands.stuck(state) { $0 == command } == [command])
        #expect(!Hands.busy(HandsState(pressed: false)) { _ in false })
    }

    @Test func screenOwnerOnlyCallsAModifierOursWhenOurDownWasLastAndOld() {
        let clock = HandsClock()
        let owner = ScreenOwner(now: { clock.ns })
        owner.noteModifier(command, down: true, ours: true)
        #expect(!owner.ourModifierHeld(command, forMs: 2000))  // just now
        clock.ns = 2_000_000_000
        #expect(owner.ourModifierHeld(command, forMs: 2000))
        owner.noteModifier(command, down: true, ours: false)  // the user pressed it since
        clock.ns = 9_000_000_000
        #expect(!owner.ourModifierHeld(command, forMs: 2000))  // held by the user: never stuck
        #expect(!owner.ourModifierHeld(shift, forMs: 2000))  // never seen go down: the user's
        owner.noteModifier(shift, down: true, ours: true)
        owner.noteModifier(shift, down: false, ours: true)
        clock.ns = 20_000_000_000
        #expect(!owner.ourModifierHeld(shift, forMs: 2000))
    }

    @Test func capsLockIsNeverAModifierHere() {
        #expect(!Hands.modifierCodes.contains(57))
        #expect(Hands.modifierCodes == [54, 55, 56, 58, 59, 60, 61, 62, 63])
    }
}

final class HandsClock: @unchecked Sendable {
    var ns: Int64 = 0
}
