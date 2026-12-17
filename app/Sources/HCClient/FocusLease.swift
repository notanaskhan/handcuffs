import Synchronization

/// F053 (contract docs/sprints/F053.md Rev 1 § 2.2, Rev 3 § 3.4): the one focus lease of this process. An act
/// (from ladder row 7 until its executor returns), a bring step and a restore step each take it, so a
/// bring-forward is refused `busy` while an act is in flight and vice versa. Never held during the hold
/// between a bring step and its restore step: acts run then. Built once, in `ClientApp` (guardrail).
public final class FocusLease: Sendable {
    public enum Holder: Sendable, Equatable {
        case act, bringForward, restore
    }

    private let current = Mutex<Holder?>(nil)

    public init() {}

    /// Takes the lease for `holder` iff nobody holds it.
    public func tryTake(_ holder: Holder) -> Bool {
        current.withLock { held in
            guard held == nil else { return false }
            held = holder
            return true
        }
    }

    /// Gives the lease back iff `holder` holds it (a no-op otherwise).
    public func release(_ holder: Holder) {
        current.withLock { held in
            if held == holder { held = nil }
        }
    }

    public var holder: Holder? { current.withLock { $0 } }
}
