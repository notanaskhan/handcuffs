import Foundation

// HCInput (F032): the held key/button ledger and the `EventSink` seam it posts through.
// Value types only here (Foundation, no CoreGraphics); `RealEventSink` maps them to CGEvents.

/// A modifier key. Each maps to its left-side virtual keycode and one event flag; we only post the
/// left ones, so left and right are not told apart.
public enum Modifier: CaseIterable, Hashable, Sendable {
    case command, shift, option, control, function

    /// kVK_Command 55, kVK_Shift 56, kVK_Option 58, kVK_Control 59, kVK_Function 63.
    public var keycode: UInt16 {
        switch self {
        case .command: 55
        case .shift: 56
        case .option: 58
        case .control: 59
        case .function: 63
        }
    }
}

/// A mouse button. `other` is a `CGMouseButton` raw value 2...31 (3–31 are extra buttons in USB order).
public enum MouseButton: Hashable, Sendable {
    case left, right
    case other(UInt8)

    public var isValid: Bool {
        if case .other(let number) = self { return (2...31).contains(number) }
        return true
    }
}

/// One thing that can be held down.
public enum HeldInput: Hashable, Sendable {
    /// A non-modifier virtual keycode in 0...127. The modifier and lock keycodes 54–63 must use
    /// `.modifier`.
    case key(UInt16)
    case modifier(Modifier)
    case button(MouseButton)

    /// Keycodes 54–63: right command, command, shift, caps lock, option, control, right shift,
    /// right option, right control, function.
    public static let modifierKeycodes: ClosedRange<UInt16> = 54...63

    /// False for inputs the ledger never records or posts.
    public var isValid: Bool {
        switch self {
        case .key(let code): code <= 127 && !Self.modifierKeycodes.contains(code)
        case .modifier: true
        case .button(let button): button.isValid
        }
    }
}

/// A point in global display coordinates, for button events.
public struct InputPoint: Equatable, Sendable {
    public var x: Double
    public var y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

/// What a sink posts: one down or up, to one pid.
public struct InputEvent: Equatable, Sendable {
    public var input: HeldInput
    public var down: Bool
    /// The modifiers held for `pid` after this event.
    public var flags: Set<Modifier>
    /// Buttons only: the point recorded with the down (a button event without one is not posted: the real sink throws `couldNotCreate`).
    public var location: InputPoint?
    public var pid: Int32
    /// keystroke-typing (F184): keys only, the Unicode string the event carries in place of the keycode's own
    /// character (`CGEvent.keyboardSetUnicodeString`), at most `HeldLedger.maxUnicodeUnits` UTF-16 units; empty
    /// for every other event.
    public var text: [UInt16]
    /// vision-core: buttons only, the click count of a double or triple click (`mouseEventClickState`); 0 for
    /// every other event (the field is left alone).
    public var clickState: Int

    public init(
        input: HeldInput, down: Bool, flags: Set<Modifier>, location: InputPoint?, pid: Int32,
        text: [UInt16] = [], clickState: Int = 0
    ) {
        self.input = input
        self.down = down
        self.flags = flags
        self.location = location
        self.pid = pid
        self.text = text
        self.clickState = clickState
    }
}

/// vision-core: pointer motion that holds nothing down (so the ledger records nothing): a move, a drag step
/// while the left button is held, or a scroll at a point. `flags` are the modifiers the ledger holds now.
public struct MotionEvent: Equatable, Sendable {
    public enum Kind: Equatable, Sendable {
        case move
        case drag
        /// Wheel lines: positive `dy` scrolls up, positive `dx` scrolls left (CGEvent's sign convention).
        case scroll(dx: Int32, dy: Int32)
    }

    public var kind: Kind
    public var location: InputPoint
    public var flags: Set<Modifier>

    public init(kind: Kind, location: InputPoint, flags: Set<Modifier> = []) {
        self.kind = kind
        self.location = location
        self.flags = flags
    }
}

/// One ledger row. `agent` flows with every action path; release on stop ignores it.
/// F064: `startMs` is the process start of `pid` when the down was recorded (`ProcessStart.started`); an up
/// is posted only while the pid still has that start. The ledger never holds an entry without one.
public struct HeldEntry: Equatable, Sendable {
    public var input: HeldInput
    public var pid: Int32
    public var agent: String
    public var location: InputPoint?
    public var startMs: Int64?

    public init(
        input: HeldInput, pid: Int32, agent: String, location: InputPoint? = nil, startMs: Int64? = nil
    ) {
        self.input = input
        self.pid = pid
        self.agent = agent
        self.location = location
        self.startMs = startMs
    }
}

/// The outcome of one `down` or `up`.
public enum PostResult: Equatable, Sendable {
    case posted
    /// The sink threw. The entry is kept, so a later release retries it.
    case failed
    /// A down after a stop, or an up after a stop for anything the ledger doesn't hold: nothing posted.
    case sealed
    /// An input that is never recorded or posted (see `HeldInput.isValid`), or a button without a point.
    case invalid
    /// A new down refused only because the ledger holds `HeldLedger.capacity` entries: nothing posted.
    case full
    /// A key or button down refused because a modifier on that pid is stuck (its last post failed,
    /// so the app may still see it held): nothing recorded or posted.
    case stuck
    /// F033: the journal write before the post failed (or the session isn't Live): nothing recorded or
    /// posted, because a down that a crash couldn't release later might stick for good.
    case unjournaled
    /// F064: the pid has no process with the recorded start (it quit, or the pid was reused), or a down's
    /// pid has no known start. Nothing posted; a held entry for it was removed. An up that is `.gone` counts
    /// as released.
    case gone
}

/// What `releaseAll()` did. `elapsed` is measured on the ledger's injected clock.
public struct ReleaseReport: Equatable, Sendable {
    public var released: [HeldEntry]
    public var failed: [HeldEntry]
    public var elapsed: TimeInterval
    /// F033: the journal rewrite after the release failed (the stale entries cost a spare up later).
    public var journalFailed: Bool
    /// F064: entries dropped without an up because their process is gone (quit, or pid reused).
    public var skipped: [HeldEntry]

    public init(
        released: [HeldEntry], failed: [HeldEntry], elapsed: TimeInterval, journalFailed: Bool = false,
        skipped: [HeldEntry] = []
    ) {
        self.released = released
        self.failed = failed
        self.elapsed = elapsed
        self.journalFailed = journalFailed
        self.skipped = skipped
    }
}
