import Synchronization

/// F185 (ADR 0051, contract docs/sprints/F185.md § 0.4): the per-agent task fence. A `task_cancel{task_seq: n}`
/// raises the agent's fence to `n`; from then on every `act` and `bring_forward` of that agent whose MAC-covered
/// `task_seq` is ≤ the fence is refused `replaced`.
///
/// - Per agent: a cancel for one agent never fences another (agent ids compared byte for byte).
/// - Max only: a lower or equal cancel leaves it as it is (`raise` says whether it moved).
/// - One per process, for the client's lifetime: re-arming (a new Live period) never lowers or resets it.
public final class TaskFence: Sendable {
    private let fences = Mutex<[[UInt8]: Int64]>([:])

    public init() {}

    /// Raises `agent`'s fence to `seq`. True when it moved (a higher seq than before), false for a lower or
    /// equal one (a no-op).
    @discardableResult
    public func raise(agent: String, seq: Int64) -> Bool {
        fences.withLock { table in
            let key = Array(agent.utf8)
            if let current = table[key], current >= seq { return false }
            table[key] = seq
            return true
        }
    }

    /// Whether `agent`'s task `seq` was cancelled (at or below its fence).
    public func refuses(agent: String, seq: Int64) -> Bool {
        fences.withLock { table in
            guard let fence = table[Array(agent.utf8)] else { return false }
            return seq <= fence
        }
    }

    /// The agent's fence (0 when none was raised). For tests and the log only.
    public func level(agent: String) -> Int64 { fences.withLock { $0[Array(agent.utf8)] ?? 0 } }
}
