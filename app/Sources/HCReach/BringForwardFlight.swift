import Foundation

// The engine's per-run state and the frontmost decision (F052; split out of BringForward.swift).

/// The two apps of one run.
struct Pair {
    var home: ActivationFacts
    var target: ActivationFacts
}

/// What `run` and `abort()` share while a run is in flight.
struct Flight {
    var home: ActivationFacts
    var target: ActivationFacts
    var activationReturned = false
    var aborted = false
    /// Set only by a restore that started after the activate call returned.
    var restoredAfterReturn = false
    var restoreResult: (RestoreResult, Int64)?
    var settledAfterReturn = false
    /// One settle re-activation per run, shared with `abort()`.
    var reactivated = false
    /// The third app the user moved to, if any: re-activated instead of home.
    var userChoice: Int32?
    /// The target was frontmost at least once in this run.
    var targetSeen = false
    /// The target's activate call returned `.denied` (nothing was requested of the system).
    var activationDenied = false
    /// D5: every frontmost decision's answers, copied into the span at the end.
    var reads = FrontReads()
}

extension FrontKind {
    /// Rev 7: the per-app `AXFrontmost` answers of target and home come first; only when neither says "me"
    /// (or a read failed) is the system-wide answer (`named`, read lazily) used. A system-wide "me" for home or
    /// target when both said "not me" contradicts them, so it is unknown.
    static func resolve(target: Bool?, home: Bool?, named: () -> FrontKind) -> FrontKind {
        if target == true && home != true { return .target }
        if home == true && target != true { return .home }
        let answer = named()
        if target == false && home == false, answer == .home || answer == .target { return .unknown }
        return answer
    }
}

/// Timing helpers of the engine (split out of BringForward.swift, F185: the file stays under 400 lines).
extension BringForward {
    func finish(_ outcome: BringForwardOutcome, _ span: BringForwardSpan, _ start: C.Instant)
        -> BringForwardReport
    {
        var span = span
        span.checkUs = micros(start)
        span.totalUs = span.checkUs
        return BringForwardReport(outcome: outcome, span: span)
    }

    func micros(_ since: C.Instant) -> Int64 {
        let elapsed = since.duration(to: clock.now)
        return elapsed.components.seconds * 1_000_000 + elapsed.components.attoseconds / 1_000_000_000_000
    }

    static func micros(_ duration: Duration) -> Int64 {
        duration.components.seconds * 1_000_000 + duration.components.attoseconds / 1_000_000_000_000
    }

    /// Microseconds left from `since` until `limit` has passed (negative once past it).
    func micros(_ since: C.Instant, until limit: Duration) -> Int64 {
        let left = limit - since.duration(to: clock.now)
        return left.components.seconds * 1_000_000 + left.components.attoseconds / 1_000_000_000_000
    }
}
