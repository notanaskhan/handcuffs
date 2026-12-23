import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// vision-p2 (ADR 0076): the only HID-tap key chords are ⌘Space and ⌃←/⌃→, posted whole through the ledger.
extension HCInputTests {
    @Test func onlyTheThreeSystemChordsMatch() {
        #expect(SystemChord.matching(modifiers: [.command], keycode: 49) == .spotlight)
        #expect(SystemChord.matching(modifiers: [.control], keycode: 123) == .spaceLeft)
        #expect(SystemChord.matching(modifiers: [.control], keycode: 124) == .spaceRight)
        #expect(SystemChord.matching(modifiers: [.command, .shift], keycode: 49) == nil)
        #expect(SystemChord.matching(modifiers: [], keycode: 49) == nil)
        #expect(SystemChord.matching(modifiers: [.command], keycode: 48) == nil)  // cmd+tab
        #expect(SystemChord.matching(modifiers: [.control], keycode: 125) == nil)
        #expect(SystemChord.allCases.count == 3)
    }

    @Test func aChordPostsWholeAndHoldsNothing() {
        let rig = LedgerRig()
        #expect(rig.ledger.chord(.spotlight, pid: pidA) == .posted)
        #expect(rig.sink.chords == [.spotlight])
        #expect(rig.ledger.held.isEmpty && rig.sink.events.isEmpty)
    }

    @Test func noChordAfterAStop() {
        let rig = LedgerRig()
        rig.ledger.releaseAll()
        #expect(rig.ledger.chord(.spaceLeft, pid: pidA) == .sealed)
        #expect(rig.sink.chords.isEmpty)
    }

    @Test func theMarkerIsTheStopTapsMarker() {
        #expect(InputMarker.value == 0x6863_6375_6666_7331)
    }
}
