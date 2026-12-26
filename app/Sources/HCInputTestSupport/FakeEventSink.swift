import Foundation
import HCInput

/// Records every event a `HeldLedger` posts, in order. Builds no `CGEvent`, posts nothing.
/// Can be scripted to fail chosen events, to advance a clock per post, and to run a hook first.
public final class FakeEventSink: EventSink, @unchecked Sendable {
    /// One scripted failure target: an input going up or down.
    public struct Match: Hashable, Sendable {
        public var input: HeldInput
        public var down: Bool

        public init(_ input: HeldInput, down: Bool) {
            self.input = input
            self.down = down
        }
    }

    private let lock = NSLock()
    private var recorded: [InputEvent] = []
    private var moved: [MotionEvent] = []
    private var failures: [Match: Int] = [:]
    private var attemptCount = 0
    private let clock: ManualInputClock?
    private let step: TimeInterval
    private let onPost: (@Sendable (InputEvent) -> Void)?
    private var after: (@Sendable (InputEvent) -> Void)?
    /// pointer-click: runs after each successful post (on the poster's thread, under the ledger's lock: it must
    /// never call back into the ledger), e.g. a fake app reacting to a click.
    public var afterPost: (@Sendable (InputEvent) -> Void)? {
        get { lock.withLock { after } }
        set { lock.withLock { after = newValue } }
    }

    /// - Parameters:
    ///   - clock: advanced by `step` on every post attempt, when given.
    ///   - onPost: runs first on every post attempt (before any scripted failure), on the poster's thread.
    public init(
        clock: ManualInputClock? = nil, step: TimeInterval = 0,
        onPost: (@Sendable (InputEvent) -> Void)? = nil
    ) {
        self.clock = clock
        self.step = step
        self.onPost = onPost
    }

    /// The events that posted successfully, in order.
    public var events: [InputEvent] { lock.withLock { recorded } }

    /// vision-core: the pointer motions that posted, in order.
    public var motions: [MotionEvent] { lock.withLock { moved } }

    private var afterMoving: (@Sendable (MotionEvent) -> Void)?
    /// R3: runs after each posted motion (outside the sink's lock, under the ledger's: it must never call back
    /// into the ledger), e.g. a fake menu opening under the pointer or a slider's thumb following a drag.
    public var afterMotion: (@Sendable (MotionEvent) -> Void)? {
        get { lock.withLock { afterMoving } }
        set { lock.withLock { afterMoving = newValue } }
    }

    public func postMotion(_ motion: MotionEvent) throws {
        let hook = lock.withLock { () -> (@Sendable (MotionEvent) -> Void)? in
            moved.append(motion)
            return afterMoving
        }
        hook?(motion)
    }

    private var chordList: [SystemChord] = []

    /// vision-p2: the system chords that posted, in order.
    public var chords: [SystemChord] { lock.withLock { chordList } }

    public func postChord(_ chord: SystemChord) throws {
        lock.withLock { chordList.append(chord) }
    }

    private var mediaList: [MediaKey] = []

    /// sys-controls: the media keys that posted, in order.
    public var mediaKeys: [MediaKey] { lock.withLock { mediaList } }

    public func postMedia(_ key: MediaKey) throws {
        lock.withLock { mediaList.append(key) }
    }

    private var modifierUps: [Modifier] = []

    /// fix-actions: the chord modifiers released at the HID tap, in order.
    public var releasedModifiers: [Modifier] { lock.withLock { modifierUps } }

    public func postModifierUp(_ modifier: Modifier) throws {
        lock.withLock { modifierUps.append(modifier) }
    }

    /// Every call to `post`, including ones that threw.
    public var attempts: Int { lock.withLock { attemptCount } }

    /// The next `times` posts matching `match` throw `EventSinkError.couldNotCreate`.
    public func fail(_ match: Match, times: Int = 1) {
        lock.withLock { failures[match, default: 0] += times }
    }

    public func post(_ event: InputEvent) throws {
        onPost?(event)
        clock?.advance(step)
        try lock.withLock {
            attemptCount += 1
            let match = Match(event.input, down: event.down)
            if let left = failures[match], left > 0 {
                failures[match] = left - 1
                throw EventSinkError.couldNotCreate
            }
            recorded.append(event)
        }
        afterPost?(event)
    }
}

/// A monotonic clock the test moves by hand (seconds).
public final class ManualInputClock: @unchecked Sendable {
    private let lock = NSLock()
    private var value: TimeInterval

    public init(_ start: TimeInterval = 100) {
        value = start
    }

    public var now: TimeInterval { lock.withLock { value } }

    public func advance(_ seconds: TimeInterval) { lock.withLock { value += seconds } }

    /// The closure `HeldLedger` takes as its clock.
    public var source: @Sendable () -> TimeInterval { { [self] in now } }
}
