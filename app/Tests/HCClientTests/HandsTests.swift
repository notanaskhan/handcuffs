import Foundation
import HCClient
import Testing

/// fix-actions (launch test 2026-12-26): a left Shift whose key-up never came blocked every step as
/// `user_active`. A held modifier counts as the user's hands only while their own input is recent.
@Suite struct HandsTests {
    let shift: UInt16 = 56

    @Test func aKeyOrButtonDownIsAlwaysTheUser() {
        let held = HandsState(pressed: true)
        #expect(Hands.busy(held, sinceInputMs: nil))
        #expect(Hands.busy(held, sinceInputMs: 60_000))
        #expect(Hands.busy(HandsState(pressed: true, modifiers: [shift]), sinceInputMs: 60_000))
    }

    @Test func aModifierWithRecentInputIsTheUser() {
        let state = HandsState(pressed: false, modifiers: [shift])
        #expect(Hands.busy(state, sinceInputMs: 0))
        #expect(Hands.busy(state, sinceInputMs: Hands.stuckAfterMs - 1))
        #expect(Hands.stuck(state, sinceInputMs: 300).isEmpty)
    }

    @Test func aModifierHeldWithNoInputIsStuckAndIgnored() {
        let state = HandsState(pressed: false, modifiers: [shift, 55])
        #expect(!Hands.busy(state, sinceInputMs: Hands.stuckAfterMs))
        #expect(!Hands.busy(state, sinceInputMs: nil))  // no input seen since start
        #expect(Hands.stuck(state, sinceInputMs: 5_000) == [shift, 55])
        #expect(!Hands.busy(HandsState(pressed: false), sinceInputMs: 0))
    }

    @Test func capsLockIsNeverAModifierHere() {
        #expect(!Hands.modifierCodes.contains(57))
        #expect(Hands.modifierCodes == [54, 55, 56, 58, 59, 60, 61, 62, 63])
    }
}
