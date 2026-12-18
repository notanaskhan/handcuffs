import Foundation
import HCProtocol

/// The bring-forward engine (F052, ADR 0001, ADR 0024; contract docs/sprints/F052.md and Rev 2): check,
/// record home, activate the target, wait for it to become reachable (≤ 300 ms), put home back, then watch a
/// short settle for a late landing. It never fights the user: a third `.regular` app in front is their
/// choice. Every OS fact comes through the seams; time comes from the injected clock.
public final class BringForward<
    Workspace: WorkspaceBackend, Counter: AXWindowCounter, Backend: ActivationBackend, C: Clock<Duration>
>: BringForwardRunner, @unchecked Sendable {
    private let workspace: Workspace
    private let ax: Counter
    let activator: Backend
    let clock: C
    let pause: (Duration) -> Void
    private let isStopped: () -> Bool
    /// F053: Secure Event Input is on (the restore step never activates then).
    let secureInput: () -> Bool
    private let isOwn: (Int32, String?) -> Bool
    /// Rev 7: one call per poll of the wait (the manual tool's `--trace`); nil in the client.
    private let onPoll: ((BringForwardPoll) -> Void)?
    let limits: BringForwardLimits
    let lock = NSLock()
    /// The run in flight, shared with `abort()` (under `lock`).
    private var flight: Flight?
    /// F053: restore steps running now (under `lock`); counted by `inProgress`.
    var releasing = 0
    /// Set by `abort()` with nothing in flight (under `lock`): every later run is refused as stopped, the same
    /// as the stop latch. Security review MEDIUM.
    private var stopMark = false

    public init(
        workspace: Workspace, ax: Counter, activator: Backend, clock: C, pause: @escaping (Duration) -> Void,
        isStopped: @escaping () -> Bool, isOwn: @escaping (Int32, String?) -> Bool,
        onPoll: ((BringForwardPoll) -> Void)? = nil, limits: BringForwardLimits = BringForwardLimits(),
        secureInput: @escaping () -> Bool = { false }
    ) {
        precondition(BringForwardLimits.valid(limits), "bring-forward limits out of range")
        self.workspace = workspace
        self.ax = ax
        self.activator = activator
        self.clock = clock
        self.pause = pause
        self.isStopped = isStopped
        self.isOwn = isOwn
        self.limits = limits
        self.onPoll = onPoll
        self.secureInput = secureInput
    }

    /// The bring step (activate call through settle) and the restore step; never the hold between them.
    public var inProgress: Bool { lock.withLock { flight != nil || releasing > 0 } }

    public func run(_ request: BringForwardRequest) -> BringForwardReport {
        let start = clock.now
        var span = BringForwardSpan(
            agent: request.agent, actionID: request.actionID, targetBundleID: request.bundleID)
        if lock.withLock({ stopMark }) { return finish(.refused(.stopped), span, start) }
        let checked = check(request, span: &span)
        guard case .success(let pair) = checked else {
            if case .failure(let refusal) = checked { return finish(.refused(refusal), span, start) }
            return finish(.alreadyReachable, span, start)
        }
        span.checkUs = micros(start)
        // Security review MEDIUM: record the run first, so an abort from here on finds it; then re-check the
        // latch, and the abort marks under the lock, right before the activate call.
        lock.withLock { flight = Flight(home: pair.home, target: pair.target) }
        defer { lock.withLock { flight = nil } }
        let stoppedNow = isStopped()
        let refusedNow = lock.withLock { stoppedNow || stopMark || (flight?.aborted ?? true) }
        if refusedNow {
            span.homeBundleID = pair.home.bundleID
            return finish(.refused(.stopped), span, start)
        }
        span.focusChange = true
        span.stage = .activate
        let t0 = clock.now
        let rung = activator.activate(pid: pair.target.pid, from: pair.home.pid)
        span.activateUs = micros(t0)
        span.rung = rung
        let aborted = lock.withLock {
            flight?.activationReturned = true
            flight?.activationDenied = rung == .denied
            return flight?.aborted ?? false
        }
        var outcome: BringForwardOutcome
        if aborted {
            outcome = .refused(.stopped)
        } else if rung == .denied {
            outcome = .failed(.activationDenied)
        } else {
            span.stage = .wait
            outcome = wait(request, pair, since: t0, span: &span)
        }
        if request.hold, case .ok = outcome, let record = handOff(request) {
            span.reads = lock.withLock { flight?.reads } ?? span.reads
            span.returnUs = 0  // activated, not yet restored (ADR 0037): focus_change stays true
            span.totalUs = micros(start)
            span.stage = .done
            return BringForwardReport(outcome: .ok, span: span, hold: record)
        }
        span.stage = .restore
        let restore = restoreAfterReturn(pair, outcome: outcome)
        span.restore = restore.result
        span.returnUs = restore.micros
        if restore.result == .failed, case .ok = outcome { outcome = .failed(.homeNotRestored) }
        if restore.result == .failed, case .timedOut = outcome { outcome = .failed(.homeNotRestored) }
        span.totalUs = micros(start)
        if rung != .denied {
            span.stage = .settle
            let settleStart = clock.now
            settleAfterReturn(pair)
            span.settleUs = micros(settleStart)
        }
        span.stage = .done
        span.reads = lock.withLock { flight?.reads } ?? span.reads
        return BringForwardReport(outcome: outcome, span: span)
    }

    /// Stop now and put the user back (contract "abort()", Rev 2 item 2). Idempotent; with nothing in
    /// flight it does nothing. A restore that starts before the activate call returned doesn't count as
    /// "restored after the last activation", so the run restores again when the call returns.
    public func abort() {
        let claim: (pair: Pair, returned: Bool)? = lock.withLock {
            guard var current = flight else {
                stopMark = true
                return nil
            }
            current.aborted = true
            defer { flight = current }
            if current.restoredAfterReturn { return nil }
            if current.activationReturned { current.restoredAfterReturn = true }
            return (Pair(home: current.home, target: current.target), current.activationReturned)
        }
        guard let claim else { return }
        let result = restore(claim.pair)
        if claim.returned { lock.withLock { flight?.restoreResult = result } }
        let settleNow = lock.withLock {
            guard claim.returned else { return true }
            defer { flight?.settledAfterReturn = true }
            return flight?.settledAfterReturn == false
        }
        if settleNow { settle(claim.pair) }
    }

    /// F053: hands the reached target over as a hold, unless an abort already claimed the run (then the
    /// normal restore runs). Clears the flight, so a later `abort()` finds nothing in flight.
    private func handOff(_ request: BringForwardRequest) -> HoldRecord? {
        lock.withLock {
            guard let current = flight, !current.aborted, !current.restoredAfterReturn else { return nil }
            flight = nil
            return HoldRecord(
                agent: request.agent, actionID: request.actionID, target: current.target, home: current.home)
        }
    }

    // MARK: - Steps

    /// Steps 1–4: `.success` to go on, `.failure` to refuse, or nil for "already reachable".
    private func check(_ request: BringForwardRequest, span: inout BringForwardSpan) -> Result<
        Pair, BringForwardRefusal
    >? {
        if isStopped() { return .failure(.stopped) }
        let reach: ReachResult
        do {
            reach = try Reach.check(
                pid: request.pid, bundleID: request.bundleID, workspace: workspace, ax: ax)
        } catch {
            return .failure(.notTrusted)
        }
        switch reach.code {
        case .ok:
            span.reachUs = 0
            return nil
        case .offStage: break
        case .notRunning: return .failure(.notRunning)
        default: return .failure(.unreachable(reach.code))
        }
        guard let pid = reach.pid, let target = activator.facts(pid: pid), target.pid == pid,
            !target.terminated,
            target.bundleID == request.bundleID, target.launchDate == reach.launchDate
        else { return .failure(.notRunning) }
        if isOwn(pid, target.bundleID) { return .failure(.ownApp) }
        if target.hidden { return .failure(.hidden) }
        if !target.regular { return .failure(.notActivatable) }
        guard let homePID = activator.frontmost() else { return .failure(.noHome) }
        if homePID == pid { return .failure(.targetIsFrontmost) }
        guard let home = activator.facts(pid: homePID), home.pid == homePID, home.isUserApp else {
            return .failure(.noHome)
        }
        span.homeBundleID = home.bundleID
        if isStopped() { return .failure(.stopped) }
        return .success(Pair(home: home, target: target))
    }

    /// Step 6: poll until reachable, the user moves on, a stop, the target quits, or the deadline.
    /// Rev 7: with Stage Manager on or unknown, once the target is frontmost (it is arriving on stage) the
    /// deadline moves from `maxWait` to `stageMaxWait`, never past the brain's `wait_ms`.
    private func wait(
        _ request: BringForwardRequest, _ pair: Pair, since t0: C.Instant, span: inout BringForwardSpan
    ) -> BringForwardOutcome {
        let requested: Duration = .milliseconds(max(request.waitMs, 1))
        var wait = min(requested, limits.maxWait)
        let stageCap = workspace.stageManagerActive() == false ? wait : min(requested, limits.stageMaxWait)
        func report(_ front: FrontKind, _ reach: ReachNow?, at elapsedUs: Int64) {
            onPoll?(
                BringForwardPoll(
                    elapsedUs: elapsedUs, deadlineUs: Self.micros(wait), front: front, reach: reach))
        }
        while t0.duration(to: clock.now) < wait {
            pause(min(limits.pollInterval, wait - t0.duration(to: clock.now)))
            let elapsedUs = micros(t0)
            if isStopped() || lock.withLock({ flight?.aborted ?? false }) {
                report(.unknown, nil, at: elapsedUs)
                return .refused(.stopped)
            }
            let front = kind(pair)
            switch front {
            case .other(let pid):
                lock.withLock { flight?.userChoice = pid }
                report(front, nil, at: elapsedUs)
                return .refused(.userSwitched)
            case .target:
                if span.targetFrontUs == nil { span.targetFrontUs = elapsedUs }
                if stageCap > wait {
                    wait = stageCap
                    span.stageExtended = true
                }
            default: break
            }
            let remainingUs = micros(t0, until: wait)
            guard remainingUs >= 0 else { break }
            // A poll costs at most about 3 × timeout (the AX count, then the frame read's budget plus one call
            // when Stage Manager is on or unknown), so it stays inside the wait. Whole microseconds, at least
            // 1 µs: a zero timeout would mean "the global default" to AX.
            let timeout = min(limits.pollAXTimeout, Double(max(remainingUs / 3, 1)) / 1_000_000)
            let reach = Reach.reachableNow(
                pid: pair.target.pid, bundleID: request.bundleID, launchDate: pair.target.launchDate,
                workspace: workspace, ax: ax, axTimeout: timeout)
            report(front, reach, at: elapsedUs)
            switch reach {
            case .reachable:
                span.reachUs = micros(t0)
                return .ok
            case .gone: return .failed(.targetQuit)
            case .notYet: break
            }
        }
        return .timedOut
    }

    /// Step 7 for the run: skipped when `abort()` already restored after the activate call returned, and
    /// when the user moved on.
    private func restoreAfterReturn(_ pair: Pair, outcome: BringForwardOutcome) -> (
        result: RestoreResult, micros: Int64
    ) {
        if case .refused(.userSwitched) = outcome { return (.userMovedOn, 0) }
        let claimedByAbort = lock.withLock {
            defer { flight?.restoredAfterReturn = true }
            return flight?.restoredAfterReturn ?? false
        }
        guard claimedByAbort else {
            let result = restore(pair)
            lock.withLock { flight?.restoreResult = result }
            return result
        }
        // `abort()` (on another thread) is restoring: wait for its result, bounded.
        let start = clock.now
        while true {
            if let result = lock.withLock({ flight?.restoreResult }) { return result }
            guard start.duration(to: clock.now) < limits.returnBudget + limits.settle else {
                return (.failed, micros(start))
            }
            pause(limits.pollInterval)
        }
    }

    private func settleAfterReturn(_ pair: Pair) {
        let already = lock.withLock {
            defer { flight?.settledAfterReturn = true }
            return flight?.settledAfterReturn ?? false
        }
        if !already { settle(pair) }
    }

    /// Puts home back unless it's already front, gone, or the user moved on; then waits up to the budget.
    private func restore(_ pair: Pair) -> (RestoreResult, Int64) {
        let start = clock.now
        guard homeAlive(pair) else { return (.homeGone, 0) }
        var front = kind(pair)
        if front == .unknown { front = kind(pair) }  // one retry: a failed or transient read
        switch front {
        case .home: return (.notNeeded, 0)
        case .other(let pid):
            lock.withLock { flight?.userChoice = pid }
            return (.userMovedOn, 0)
        case .target: break
        case .unknown:
            // Rev 7 (live HIGH): once an activation was accepted (or might have been: the call hasn't
            // returned), we own the focus change, so an unknown or non-regular front never stops the restore.
            // Only a denied activation with the target never seen is left alone (security review LOW).
            let owned = lock.withLock {
                (flight?.targetSeen ?? false) || !(flight?.activationDenied ?? false)
            }
            guard owned else { return (.leftAlone, 0) }
        }
        _ = activator.activate(pid: pair.home.pid, from: pair.target.pid)
        while start.duration(to: clock.now) < limits.returnBudget {
            pause(limits.pollInterval)
            switch kind(pair) {
            case .home: return (.restored, micros(start))
            case .other(let pid):
                lock.withLock { flight?.userChoice = pid }
                return (.userMovedOn, micros(start))
            default: continue
            }
        }
        return (.failed, micros(start))
    }

    /// For `settle`: if the target comes to the front (a late landing), re-activate the user's choice (or
    /// home, if it's still running) once per run.
    private func settle(_ pair: Pair) {
        let start = clock.now
        while start.duration(to: clock.now) < limits.settle {
            pause(limits.pollInterval)
            guard kind(pair) == .target else { continue }
            let choice: Int32?? = lock.withLock {
                guard flight?.reactivated == false else { return nil }
                flight?.reactivated = true
                return .some(flight?.userChoice)
            }
            guard let choice else { continue }
            if let user = choice {
                _ = activator.activate(pid: user, from: pair.target.pid)
            } else if homeAlive(pair) {
                _ = activator.activate(pid: pair.home.pid, from: pair.target.pid)
            }
        }
    }

    // MARK: - Helpers

    /// Rev 7: the per-app `AXFrontmost` reads of target and home come first (each with its own short
    /// timeout); the system-wide focused-app read is the fallback, and the only way to name a third app.
    private func kind(_ pair: Pair) -> FrontKind {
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

    /// Home still the same live app (pid, bundle id and launch date).
    private func homeAlive(_ pair: Pair) -> Bool {
        guard let now = activator.facts(pid: pair.home.pid) else { return false }
        return now.pid == pair.home.pid && !now.terminated && now.bundleID == pair.home.bundleID
            && now.launchDate == pair.home.launchDate
    }

    private func finish(_ outcome: BringForwardOutcome, _ span: BringForwardSpan, _ start: C.Instant)
        -> BringForwardReport
    {
        var span = span
        span.checkUs = micros(start)
        span.totalUs = span.checkUs
        return BringForwardReport(outcome: outcome, span: span)
    }

    private func micros(_ since: C.Instant) -> Int64 {
        let elapsed = since.duration(to: clock.now)
        return elapsed.components.seconds * 1_000_000 + elapsed.components.attoseconds / 1_000_000_000_000
    }

    private static func micros(_ duration: Duration) -> Int64 {
        duration.components.seconds * 1_000_000 + duration.components.attoseconds / 1_000_000_000_000
    }

    /// Microseconds left from `since` until `limit` has passed (negative once past it).
    private func micros(_ since: C.Instant, until limit: Duration) -> Int64 {
        let left = limit - since.duration(to: clock.now)
        return left.components.seconds * 1_000_000 + left.components.attoseconds / 1_000_000_000_000
    }
}
