import Foundation

// The engine's frontmost and home helpers (split out of BringForward.swift, reach-any: the file stays under 400
// lines).
extension BringForward {
    /// Rev 7: the per-app `AXFrontmost` reads of target and home come first (each with its own short
    /// timeout); the system-wide focused-app read is the fallback, and the only way to name a third app.
    func kind(_ pair: Pair) -> FrontKind {
        let target = activator.isFrontmost(pid: pair.target.pid)
        let home = activator.isFrontmost(pid: pair.home.pid)
        var wide: FrontKind?
        let front = FrontKind.resolve(target: target, home: home) {
            let named = FrontKind.classify(
                activator.frontmost(), home: pair.home.pid, target: pair.target.pid
            ) {
                activator.facts(pid: $0)
            }
            wide = named
            return named
        }
        lock.withLock { flight?.reads.note(target: target, home: home, wide: wide) }
        if front == .target { lock.withLock { flight?.targetSeen = true } }
        return front
    }

    /// The stop latch, or this run's own cancel (F185).
    func stopped() -> Bool { isStopped() || lock.withLock { cancelled }() }

    /// Home still the same live app (pid, bundle id and launch date).
    func homeAlive(_ pair: Pair) -> Bool {
        guard let now = activator.facts(pid: pair.home.pid) else { return false }
        return now.pid == pair.home.pid && !now.terminated && now.bundleID == pair.home.bundleID
            && now.launchDate == pair.home.launchDate
    }
}
