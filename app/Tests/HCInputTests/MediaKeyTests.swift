import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// sys-controls (ADR 0078): the system media and volume keys are a closed set, posted whole (down and up in one
/// sink call) through the ledger, never after a stop.
extension HCInputTests {
    @Test func theMediaKeysAreTheSixWireNamesWithTheirIOKitKeyTypes() {
        let wire = MediaKey.allCases.map(\.rawValue)
        #expect(wire == ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"])
        // ev_keymap.h: PLAY 16, FAST 19 and REWIND 20 (the keyboard's track keys), SOUND_UP 0, SOUND_DOWN 1, MUTE 7
        #expect(MediaKey.allCases.map(\.keyType) == [16, 19, 20, 0, 1, 7])
        #expect(MediaKey.auxControlSubtype == 8)  // IOLLEvent.h NX_SUBTYPE_AUX_CONTROL_BUTTONS
        #expect(MediaKey(rawValue: "louder") == nil && MediaKey(rawValue: "PLAY_PAUSE") == nil)
    }

    @Test func theAuxEventDataCarriesTheKeyTypeAndState() {
        #expect(MediaKey.playPause.data1(down: true) == (16 << 16) | (0xA << 8))
        #expect(MediaKey.mute.data1(down: false) == (7 << 16) | (0xB << 8))
        #expect(MediaKey.data2 == -1)
    }

    @Test func aMediaKeyPostsWholeAndHoldsNothing() {
        let rig = LedgerRig()
        #expect(rig.ledger.media(.volumeUp, pid: pidA) == .posted)
        #expect(rig.sink.mediaKeys == [.volumeUp])
        #expect(rig.ledger.held.isEmpty && rig.sink.events.isEmpty && rig.sink.chords.isEmpty)
    }

    @Test func noMediaKeyAfterAStop() {
        let rig = LedgerRig()
        rig.ledger.releaseAll()
        #expect(rig.ledger.media(.playPause, pid: pidA) == .sealed)
        #expect(rig.sink.mediaKeys.isEmpty)
    }
}
