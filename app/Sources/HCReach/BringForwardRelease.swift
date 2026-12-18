import Foundation

// F053 (ADR 0037; contract docs/sprints/F053.md Rev 3 § 3.1): the restore step for a hold. One bounded step:
// home is activated at most once, only when every condition holds; otherwise everything is left alone with a
// closed reason. It never activates a third app, never retries, never re-activates during a settle, and is
// ungated (it works while stopped or unarmed): it only ever acts on the record it is given.
extension BringForward {
    /// | condition | else |
    /// |---|---|
    /// | no switch away or takeover was seen during the hold (`movedAway`) | `user_moved` |
    /// | per-app target says front, per-app home says not front, and the system-wide read names the target | `user_moved` (home or another app named / home says front) or `unknown_front` |
    /// | home is the same live app (pid, bundle id, launch date) | `home_gone` |
    /// | Secure Event Input is off | `secure_input` |
    /// The activation must start within `ReleaseLimits.startDeadline`; home must then read front within the
    /// return budget. Worst case with every read at its 50 ms timeout stays under `ReleaseLimits.cap`.
    public func release(_ record: HoldRecord, movedAway: Bool) -> ReleaseResult {
        lock.withLock { releasing += 1 }
        defer { lock.withLock { releasing -= 1 } }
        let start = clock.now
        if movedAway { return .leftAlone(.userMoved) }
        let target = record.target.pid
        let home = record.home.pid
        let targetSays = activator.isFrontmost(pid: target)
        let homeSays = activator.isFrontmost(pid: home)
        let named = activator.frontmost()
        if homeSays == true { return .leftAlone(.userMoved) }
        if let named, named != target { return .leftAlone(.userMoved) }
        // The target answers its own AXFrontmost and could lie: the system-wide read must agree (R3a).
        guard targetSays == true, homeSays == false, named == target else { return .leftAlone(.unknownFront) }
        guard Self.alive(record.home, now: activator.facts(pid: home)) else { return .leftAlone(.homeGone) }
        if secureInput() { return .leftAlone(.secureInput) }
        guard start.duration(to: clock.now) < ReleaseLimits.startDeadline else {
            return .leftAlone(.unknownFront)
        }
        let t0 = clock.now
        guard activator.activate(pid: home, from: target) != .denied else { return .leftAlone(.unknownFront) }
        while t0.duration(to: clock.now) < limits.returnBudget {
            pause(limits.pollInterval)
            if activator.isFrontmost(pid: home) == true {
                return .restored(returnUs: Self.micros(t0, clock.now))
            }
        }
        return .leftAlone(.unknownFront)
    }

    /// The same live app: pid, bundle id and launch date unchanged, not terminated.
    static func alive(_ then: ActivationFacts, now: ActivationFacts?) -> Bool {
        guard let now else { return false }
        return now.pid == then.pid && !now.terminated && now.bundleID == then.bundleID
            && now.launchDate == then.launchDate
    }

    static func micros(_ from: C.Instant, _ to: C.Instant) -> Int64 {
        let elapsed = from.duration(to: to)
        return elapsed.components.seconds * 1_000_000 + elapsed.components.attoseconds / 1_000_000_000_000
    }
}
