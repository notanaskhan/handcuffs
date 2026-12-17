import Synchronization

/// F036 (docs/sprints/F036.md § 2.1, ADR 0030): the client's one Live state. One Live period per process:
/// `idle → armed → ended`, never back, so nothing ever re-arms after a stop or a disarm in this process.
///
/// `isLive` is a lock-free atomic load (F035 security fix): the stop tap's health poll, the held-input journal
/// and any other reader may call it while holding their own locks. No lock of any kind lives in this type
/// (guardrail G8). Swift `Synchronization.Atomic` (macOS 15+; our floor is 26):
/// https://developer.apple.com/documentation/synchronization/atomic
public final class LiveArming: Sendable {
    static let idle: UInt8 = 0
    static let armed: UInt8 = 1
    static let ended: UInt8 = 2

    private let state = Atomic<UInt8>(0)

    public init() {}

    /// True only between a successful `tryArm()` and `end()`.
    public var isLive: Bool { state.load(ordering: .acquiring) == Self.armed }

    /// True until the first `tryArm()` or `end()`.
    public var isIdle: Bool { state.load(ordering: .acquiring) == Self.idle }

    /// `idle → armed`, once per process. False if already armed or ended.
    public func tryArm() -> Bool {
        state.compareExchange(
            expected: Self.idle, desired: Self.armed, ordering: .acquiringAndReleasing
        ).exchanged
    }

    /// Ends Live for good (from any state). True iff it was armed.
    @discardableResult
    public func end() -> Bool {
        state.exchange(Self.ended, ordering: .acquiringAndReleasing) == Self.armed
    }
}
