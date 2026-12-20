// F185 (protocol v1.9, ADR 0051): a new task replaces the running one. Agent-scoped; no text, counts and a closed
// enum only.

/// brain → client: cancel this agent's task; every `act` / `bring_forward` with `task_seq` ≤ this is refused.
public struct TaskCancelBody: Codable, Sendable, Equatable {
    public var taskSeq: Int64

    public init(taskSeq: Int64) {
        self.taskSeq = taskSeq
    }
}

/// client → brain: the agent's held input was released (`released` ups posted, `failed` that could not be) and its
/// hold ended (`hold`). `failed > 0` makes the brain stop globally.
public struct TaskCancelledBody: Codable, Sendable, Equatable {
    public var taskSeq: Int64
    public var released: Int
    public var failed: Int
    public var hold: BringBackStatus

    public init(taskSeq: Int64, released: Int, failed: Int, hold: BringBackStatus) {
        self.taskSeq = taskSeq
        self.released = min(max(released, 0), 1024)
        self.failed = min(max(failed, 0), 1024)
        self.hold = hold
    }
}
