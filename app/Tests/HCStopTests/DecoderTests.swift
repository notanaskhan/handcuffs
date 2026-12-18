import CoreGraphics
import Foundation
import HCStop
import Testing

/// Builds a key event in memory. It is never posted.
private func keyEvent(
    _ keycode: CGKeyCode, autorepeat: Int64? = nil, flags: CGEventFlags = [], source: Int64? = nil
) throws -> CGEvent {
    let event = try #require(CGEvent(keyboardEventSource: nil, virtualKey: keycode, keyDown: true))
    if let autorepeat { event.setIntegerValueField(.keyboardEventAutorepeat, value: autorepeat) }
    if let source { event.setIntegerValueField(.eventSourceUnixProcessID, value: source) }
    event.flags = flags
    return event
}

/// The decoded key, without its source pid (that is the source tests' subject).
private func key(_ event: TapEvent?) -> (keycode: Int64, autorepeat: Bool)? {
    guard case .keyDown(let down) = event else { return nil }
    return (down.keycode, down.autorepeat)
}

/// `KeyEventDecoder` (contract Rev 2 item 5; F053: source pid and mouse-downs).
extension HCStopTests {
    @Test func decodesEscKeyDown() throws {
        let decoded = key(KeyEventDecoder.decode(type: .keyDown, event: try keyEvent(53, autorepeat: 0)))
        #expect(decoded?.keycode == 53 && decoded?.autorepeat == false)
    }

    @Test func decodesAutoRepeatEsc() throws {
        let decoded = key(KeyEventDecoder.decode(type: .keyDown, event: try keyEvent(53, autorepeat: 1)))
        #expect(decoded?.keycode == 53 && decoded?.autorepeat == true)
    }

    @Test func decodesOtherKeys() throws {
        let decoded = key(KeyEventDecoder.decode(type: .keyDown, event: try keyEvent(0)))
        #expect(decoded?.keycode == 0 && decoded?.autorepeat == false)
    }

    @Test func escWithModifiersStillDecodesAsEsc() throws {
        let event = try keyEvent(53, autorepeat: 0, flags: [.maskCommand, .maskShift])
        let decoded = key(KeyEventDecoder.decode(type: .keyDown, event: event))
        #expect(decoded?.keycode == 53 && decoded?.autorepeat == false)
    }

    @Test func aKeyDownCarriesItsSourcePid() throws {
        let event = try keyEvent(0, autorepeat: 0, source: 4242)
        #expect(
            KeyEventDecoder.decode(type: .keyDown, event: event)
                == .keyDown(KeyDown(keycode: 0, autorepeat: false, sourcePID: 4242)))
    }

    @Test func mouseDownsDecodeWithTheirSourcePid() throws {
        // The decoder reads the type it is given and the source field (tests build key events only: the
        // input guardrail bans building mouse events in tests).
        let event = try keyEvent(0, source: 77)
        #expect(KeyEventDecoder.decode(type: .leftMouseDown, event: event) == .mouseDown(sourcePID: 77))
        #expect(KeyEventDecoder.decode(type: .rightMouseDown, event: event) == .mouseDown(sourcePID: 77))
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
        #expect(KeyEventDecoder.decode(type: .leftMouseUp, event: event) == nil)
        #expect(KeyEventDecoder.decode(type: .mouseMoved, event: event) == nil)
    }
}
