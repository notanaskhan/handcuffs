import Foundation

/// sys-controls (ADR 0078): the only system media and volume keys ever posted, a closed set (the wire names of
/// the `media` tool). Each is posted at the HID tap as one complete aux-control pair (key down, key up) in a
/// single sink call, so nothing stays held. The real sink builds them with
/// `NSEvent.otherEvent(with: .systemDefined, …, subtype: 8, data1:, data2: -1)` and posts its `cgEvent`.
///
/// Constants from the macOS 27.3 SDK headers (checked 2026-12-24):
/// IOKit/hidsystem/ev_keymap.h `NX_KEYTYPE_SOUND_UP` 0, `NX_KEYTYPE_SOUND_DOWN` 1, `NX_KEYTYPE_MUTE` 7,
/// `NX_KEYTYPE_PLAY` 16, `NX_KEYTYPE_FAST` 19, `NX_KEYTYPE_REWIND` 20 (the keys an Apple keyboard's F7-F9 send);
/// IOKit/hidsystem/IOLLEvent.h `NX_SUBTYPE_AUX_CONTROL_BUTTONS` 8, `NX_KEYDOWN` 10, `NX_KEYUP` 11.
public enum MediaKey: String, CaseIterable, Equatable, Sendable {
    case playPause = "play_pause"
    case next
    case previous
    case volumeUp = "volume_up"
    case volumeDown = "volume_down"
    case mute

    /// `NSEvent.EventSubtype` value for aux control buttons.
    public static let auxControlSubtype: Int16 = 8
    /// `data2` of an aux-control event (unused: -1).
    public static let data2 = -1

    public var keyType: Int {
        switch self {
        case .playPause: 16
        case .next: 19
        case .previous: 20
        case .volumeUp: 0
        case .volumeDown: 1
        case .mute: 7
        }
    }

    /// The key state nibble: NX_KEYDOWN (0xA) or NX_KEYUP (0xB).
    public static func state(down: Bool) -> Int { down ? 0xA : 0xB }

    /// `data1`: the key type in the high 16 bits, the state in bits 8-15.
    public func data1(down: Bool) -> Int { (keyType << 16) | (Self.state(down: down) << 8) }
}
