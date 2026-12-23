import Foundation

/// The only OS seam for posting input. Tests use a fake; `RealEventSink` is compiled and never run
/// in tests. Only `HeldLedger` calls `post` (a static check enforces it), so every down is recorded.
public protocol EventSink: Sendable {
    /// Posts one event to `event.pid`. Synchronous and short: one event built, one post.
    func post(_ event: InputEvent) throws
    /// vision-core: one pointer motion (move, drag step, scroll). Only `HeldLedger.motion` calls it.
    func postMotion(_ motion: MotionEvent) throws
}

extension EventSink {
    /// A sink that can't move the pointer refuses (nothing is posted).
    public func postMotion(_ motion: MotionEvent) throws { throw EventSinkError.couldNotCreate }
}

public enum EventSinkError: Error, Equatable, Sendable {
    /// The event could not be built (`CGEvent(...)` returned nil). `postToPid` itself reports nothing.
    case couldNotCreate
}
