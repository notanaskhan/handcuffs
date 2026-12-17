import Foundation

/// F064 (ADR 0039): what a process-start read says about a pid, three ways. The held ledger stores the start
/// with every down and compares it before every up, so an up never lands in a different process that got the
/// same pid. A read **error** is not proof of reuse: the ledger still posts the up then (a missing up can
/// leave a key stuck), but it never records a down without a known start.
public enum ProcessStart: Equatable, Sendable {
    /// The pid runs, and started at this many whole ms since 1970.
    case started(Int64)
    /// No process has that pid.
    case noProcess
    /// The read failed for another reason.
    case unknown
}
