import CoreGraphics
import Foundation
import HCStop
import Testing

/// Builds a key event in memory. It is never posted.
private func keyEvent(_ keycode: CGKeyCode, autorepeat: Int64? = nil, flags: CGEventFlags = []) throws
    -> CGEvent
{
    let event = try #require(CGEvent(keyboardEventSource: nil, virtualKey: keycode, keyDown: true))
    if let autorepeat { event.setIntegerValueField(.keyboardEventAutorepeat, value: autorepeat) }
    event.flags = flags
    return event
}

/// `KeyEventDecoder` (contract Rev 2 item 5).
extension HCStopTests {
    @Test func decodesEscKeyDown() throws {
        let event = try keyEvent(53, autorepeat: 0)
        #expect(
            KeyEventDecoder.decode(type: .keyDown, event: event)
                == .keyDown(KeyDown(keycode: 53, autorepeat: false)))
    }

    @Test func decodesAutoRepeatEsc() throws {
        let event = try keyEvent(53, autorepeat: 1)
        #expect(
            KeyEventDecoder.decode(type: .keyDown, event: event)
                == .keyDown(KeyDown(keycode: 53, autorepeat: true)))
    }

    @Test func decodesOtherKeys() throws {
        let event = try keyEvent(0)
        #expect(
            KeyEventDecoder.decode(type: .keyDown, event: event)
                == .keyDown(KeyDown(keycode: 0, autorepeat: false)))
    }

    @Test func escWithModifiersStillDecodesAsEsc() throws {
        let event = try keyEvent(53, autorepeat: 0, flags: [.maskCommand, .maskShift])
        #expect(
            KeyEventDecoder.decode(type: .keyDown, event: event)
                == .keyDown(KeyDown(keycode: 53, autorepeat: false)))
    }

    @Test func disabledTypesDecodeAsDisabledNeverAsKeys() throws {
        let event = try keyEvent(53, autorepeat: 0)
        #expect(KeyEventDecoder.decode(type: .tapDisabledByTimeout, event: event) == .disabled(.timeout))
        #expect(KeyEventDecoder.decode(type: .tapDisabledByUserInput, event: event) == .disabled(.userInput))
    }

    @Test func otherTypesAreIgnored() throws {
        let event = try keyEvent(53, autorepeat: 0)
        #expect(KeyEventDecoder.decode(type: .keyUp, event: event) == nil)
        #expect(KeyEventDecoder.decode(type: .flagsChanged, event: event) == nil)
        #expect(KeyEventDecoder.decode(type: .leftMouseDown, event: event) == nil)
    }
}
