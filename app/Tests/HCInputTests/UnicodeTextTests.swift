import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// keystroke-typing (F184): a key event may carry a Unicode string; nothing else may, and never over the cap.
extension HCInputTests {
    private func ledger(_ sink: FakeEventSink) -> HeldLedger {
        let starts = FakeProcessStarts()
        return HeldLedger(sink: sink, processStart: starts.source)
    }

    @Test func aKeyCarriesItsTextOnBothEvents() {
        let sink = FakeEventSink()
        let ledger = ledger(sink)
        var stamp: Int64?
        let text = Array("cats".utf16)
        #expect(ledger.down(.key(0), pid: 7, agent: "a", text: text, started: &stamp) == .posted)
        #expect(ledger.up(.key(0), pid: 7, agent: "a", text: text) == .posted)
        #expect(sink.events.map(\.text) == [text, text])
        #expect(ledger.held.isEmpty)
    }

    @Test func textOnAModifierOrButtonOrOverTheCapIsInvalid() {
        let sink = FakeEventSink()
        let ledger = ledger(sink)
        var stamp: Int64?
        let long = Array(repeating: UInt16(0x61), count: HeldLedger.maxUnicodeUnits + 1)
        #expect(ledger.down(.modifier(.shift), pid: 7, agent: "a", text: [0x61], started: &stamp) == .invalid)
        #expect(
            ledger.down(
                .button(.left), pid: 7, agent: "a", at: InputPoint(x: 1, y: 1), text: [0x61], started: &stamp)
                == .invalid)
        #expect(ledger.down(.key(0), pid: 7, agent: "a", text: long, started: &stamp) == .invalid)
        #expect(ledger.up(.key(0), pid: 7, agent: "a", text: long) == .invalid)
        #expect(sink.attempts == 0 && ledger.held.isEmpty)
        let full = Array(repeating: UInt16(0x61), count: HeldLedger.maxUnicodeUnits)
        #expect(ledger.down(.key(0), pid: 7, agent: "a", text: full, started: &stamp) == .posted)
    }

    @Test func aReleaseAfterAStopCarriesNoText() {
        let sink = FakeEventSink()
        let ledger = ledger(sink)
        var stamp: Int64?
        _ = ledger.down(.key(0), pid: 7, agent: "a", text: [0x61], started: &stamp)
        _ = ledger.releaseAll()
        #expect(sink.events.last?.down == false && sink.events.last?.text == [])
    }
}
