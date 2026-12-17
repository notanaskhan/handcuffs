import Foundation

/// F033: where a `HeldLedger` persists what it holds, so a crash or SIGKILL can be released at the next
/// client start. `write` replaces the whole snapshot; an empty snapshot means "nothing is held" (the
/// real journal deletes its file).
///
/// It runs under the ledger lock, between recording a down and posting it (write-ahead), so it must be
/// quick and must never call back into the ledger. A throw refuses the down: nothing is posted.
public protocol LedgerJournal: Sendable {
    func write(_ entries: [HeldEntry]) throws
}

/// The default journal: keeps nothing (F032 behaviour).
public struct NoJournal: LedgerJournal {
    public init() {}

    public func write(_ entries: [HeldEntry]) throws {}
}
