import Foundation

/// A lock-guarded copy of the observe handler's Private mode latch (F052 contract Rev 2, optional item), so
/// the bring-forward handler can read it without touching the observe queue. Seeded from the env latch the
/// brain sets at spawn; `ObserveService` updates it whenever its latch changes. Like the latch, it never
/// goes back to `off` once something was latched.
public final class PrivacyMirror: @unchecked Sendable {
    private let lock = NSLock()
    private var current: PrivateLatch.State

    public init(_ latch: PrivateLatch) {
        current = latch.state
    }

    public var state: PrivateLatch.State { lock.withLock { current } }

    public func update(_ state: PrivateLatch.State) {
        lock.withLock {
            if case .off = state, current != .off { return }
            current = state
        }
    }
}
