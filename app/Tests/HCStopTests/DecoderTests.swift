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
        #expect(KeyEventDecoder.decode(type: .leftMouseUp, event: event) == nil)
        // vision-p2 (ADR 0076): a mouse move is now `.pointer` activity (tested below), never a key.
        #expect(KeyEventDecoder.decode(type: .otherMouseUp, event: event) == nil)
    }

    // fix-actions (security review HIGH): modifier presses reach the hands check, with their source.
    @Test func modifierChangesDecodeWithTheirSideAndSource() throws {
        let down = try keyEvent(56, flags: CGEventFlags(rawValue: 0x2_0002), source: 77)
        #expect(
            KeyEventDecoder.decode(type: .flagsChanged, event: down, ownPID: 1)
                == .modifier(ModifierChange(keycode: 56, down: true, sourcePID: 77)))
        let leftUpRightHeld = try keyEvent(56, flags: CGEventFlags(rawValue: 0x2_0004), source: 77)
        #expect(
            KeyEventDecoder.decode(type: .flagsChanged, event: leftUpRightHeld, ownPID: 1)
                == .modifier(ModifierChange(keycode: 56, down: false, sourcePID: 77)))
        let marked = try keyEvent(55, flags: CGEventFlags(rawValue: 0x10_0008))
        marked.setIntegerValueField(.eventSourceUserData, value: EventMarker.value)
        #expect(
            KeyEventDecoder.decode(type: .flagsChanged, event: marked, ownPID: 9)
                == .modifier(ModifierChange(keycode: 55, down: true, sourcePID: 9)))
        // Caps Lock is never a modifier here
        #expect(KeyEventDecoder.decode(type: .flagsChanged, event: try keyEvent(57), ownPID: 1) == nil)
    }

    @Test func trackpadGesturesAreUserActivity() throws {
        let event = try keyEvent(0, source: 77)
        for raw: UInt32 in [18, 29, 30, 31, 34] {
            let type = try #require(CGEventType(rawValue: raw))
            #expect(KeyEventDecoder.decode(type: type, event: event, ownPID: 1) == .pointer(sourcePID: 77))
        }
    }

    // vision-p2 (ADR 0076): pointer activity and our event-source marker.
    private func activityEvent(source: Int64? = nil, marker: Int64? = nil) throws -> CGEvent {
        let event = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true))
        if let source { event.setIntegerValueField(.eventSourceUnixProcessID, value: source) }
        if let marker { event.setIntegerValueField(.eventSourceUserData, value: marker) }
        return event
    }

    @Test func pointerActivityDecodesWithItsSource() throws {
        let plain = try activityEvent(source: 77)
        for type: CGEventType in [
            .mouseMoved, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged, .otherMouseDown,
            .scrollWheel,
        ] {
            #expect(KeyEventDecoder.decode(type: type, event: plain, ownPID: 1) == .pointer(sourcePID: 77))
        }
    }

    @Test func aMarkedEventIsOursWhateverItsPid() throws {
        let marked = try activityEvent(source: 77, marker: EventMarker.value)
        #expect(KeyEventDecoder.decode(type: .mouseMoved, event: marked, ownPID: 9) == .pointer(sourcePID: 9))
        #expect(
            KeyEventDecoder.decode(type: .leftMouseDown, event: marked, ownPID: 9) == .mouseDown(sourcePID: 9)
        )
        guard case .keyDown(let key)? = KeyEventDecoder.decode(type: .keyDown, event: marked, ownPID: 9)
        else {
            Issue.record("not a key")
            return
        }
        #expect(key.sourcePID == 9)
        let other = try activityEvent(source: 77, marker: 12345)
        #expect(KeyEventDecoder.decode(type: .mouseMoved, event: other, ownPID: 9) == .pointer(sourcePID: 77))
    }

}
