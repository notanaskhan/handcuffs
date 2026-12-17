import Synchronization

/// F049 (Rev 2 V12, ADR 0033): the id of the `arm` this process accepted. Every act ticket binds it, so a
/// ticket from another Live period (or minted before F049) is refused (`bad_ticket`).
///
/// Not in `LiveArming`, which stays a lone atomic (F036 G8). `LiveHandler.arm` calls `setOnce` after every
/// pre-check and **before** `tryArm()`: the Mutex release happens-before `tryArm`'s acquiring-and-releasing
/// exchange, so a thread that loads `isLive == true` sees the tag. `setOnce` never overwrites: a lost or
/// refused `tryArm` leaves the tag and a state that can never arm again (one Live period per process,
/// ADR 0030), so the stale tag is inert.
public final class ArmTag: Sendable {
    private let stored = Mutex<String?>(nil)

    public init() {}

    /// Sets the tag iff it was never set. False (and unchanged) otherwise.
    public func setOnce(_ armID: String) -> Bool {
        stored.withLock { tag in
            guard tag == nil else { return false }
            tag = armID
            return true
        }
    }

    public var value: String? { stored.withLock { $0 } }

    /// The act's `arm_id` is this process's, byte for byte (never Unicode equivalence).
    public func matches(_ armID: String) -> Bool {
        guard let tag = value else { return false }
        return Array(tag.utf8) == Array(armID.utf8)
    }
}
