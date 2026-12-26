import Foundation

/// The only OS seam for posting input. Tests use a fake; `RealEventSink` is compiled and never run
/// in tests. Only `HeldLedger` calls `post` (a static check enforces it), so every down is recorded.
public protocol EventSink: Sendable {
    /// Posts one event to `event.pid`. Synchronous and short: one event built, one post.
    func post(_ event: InputEvent) throws
    /// vision-core: one pointer motion (move, drag step, scroll). Only `HeldLedger.motion` calls it.
    func postMotion(_ motion: MotionEvent) throws
    /// vision-p2: one whole system chord at the HID tap (see `SystemChord`). Only `HeldLedger.chord` calls it.
    func postChord(_ chord: SystemChord) throws
    /// sys-controls: one whole system media or volume key at the HID tap. Only `HeldLedger.media` calls it.
    func postMedia(_ key: MediaKey) throws
    /// fix-actions: one marked modifier key-up at the HID tap. Only `HeldLedger.releaseChordModifier` calls it.
    func postModifierUp(_ modifier: Modifier) throws
}

extension EventSink {
    /// A sink that can't move the pointer refuses (nothing is posted).
    public func postMotion(_ motion: MotionEvent) throws { throw EventSinkError.couldNotCreate }
    /// A sink that can't post a system chord refuses (nothing is posted).
    public func postChord(_ chord: SystemChord) throws { throw EventSinkError.couldNotCreate }
    /// A sink that can't post a media key refuses (nothing is posted).
    public func postMedia(_ key: MediaKey) throws { throw EventSinkError.couldNotCreate }
    /// A sink that can't post at the HID tap refuses (nothing is posted).
    public func postModifierUp(_ modifier: Modifier) throws { throw EventSinkError.couldNotCreate }
}

public enum EventSinkError: Error, Equatable, Sendable {
    /// The event could not be built (`CGEvent(...)` returned nil). `postToPid` itself reports nothing.
    case couldNotCreate
}
