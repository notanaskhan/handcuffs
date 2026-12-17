import Synchronization

/// F049 (contract § 2.3, F037 review, F052 security note): each `action_id` is acted on at most once per
/// Live period. One window per message type (act, bring_forward). Since F053 (ADR 0037) a gate decision mints
/// one ticket kind only (a focus decision `bring_forward`, any other `act`), so the windows never share an id.
///
/// Entries are `(action_id, expires_ns)`. An entry whose expiry has passed is evicted: its ticket can never
/// pass the expiry check again, so forgetting it can't let a replay through. When the window is full and
/// nothing has expired, the new act is refused (`busy`): fail closed, never evict a live id.
/// `record` is called only after the ticket, arm id and expiry checks passed, so a forged act can't burn a
/// real id (the caller's order; ActChecks row 6).
public final class ReplayWindow: Sendable {
    public enum Outcome: Equatable, Sendable {
        case fresh
        case replayed
        case full
    }

    public static let capacity = 1024
    private let entries = Mutex<[String: Int64]>([:])
    private let limit: Int

    public init(capacity: Int = ReplayWindow.capacity) {
        limit = max(capacity, 1)
    }

    public func record(_ actionID: String, expiresNs: Int64, now: Int64) -> Outcome {
        entries.withLock { seen in
            if seen[actionID] != nil { return .replayed }
            if seen.count >= limit { seen = seen.filter { $0.value >= now } }
            if seen.count >= limit { return .full }
            seen[actionID] = expiresNs
            return .fresh
        }
    }

    public var count: Int { entries.withLock { $0.count } }
}
