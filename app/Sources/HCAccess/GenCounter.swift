/// Observation generation counter, owned by HCClient (F025). The first `next()` returns 1 and each later
/// call returns exactly one more: one per observation, reachable or not (F026 Rev 2 item 7).
///
/// Not thread-safe by design: it is a value type used only from the client's observation queue.
/// `Int64` overflow traps; at one observation per millisecond that is ~292 million years away.
public struct GenCounter: Sendable {
    /// The last gen handed out; 0 before the first observation.
    public private(set) var current: Int64 = 0

    public init() {}

    public mutating func next() -> Int64 {
        current += 1
        return current
    }
}
