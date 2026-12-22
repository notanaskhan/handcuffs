import Foundation
import HCProtocol

/// What the engine's checks decided (reach-any, ADR 0070).
struct Prepared {
    /// nil: the target is already the frontmost app (fixed in place, no home, no activation).
    var pair: Pair?
    var target: ActivationFacts
    var plan: WindowRepairPlan
    /// The wait may run to `repairMaxWait` (a Space switch, an un-minimize or a new window).
    var long: Bool
}

extension BringForward {
    /// reach-any: the target is already in front but not reachable (no window yet, minimized, hidden, still
    /// arriving on stage). Runs the window steps, then polls `Reach.reachableNow` until reachable, the user moves
    /// to another app, a stop, the target quits, or the wait (≤ `repairMaxWait`, ≤ the brain's `wait_ms`) ends.
    /// Nothing is activated and no hold is handed back: there is no home to restore.
    func inPlace(
        _ request: BringForwardRequest, _ prepared: Prepared, span: BringForwardSpan, start: C.Instant
    )
        -> BringForwardReport
    {
        var span = span
        span.inPlace = true
        span.checkUs = micros(start)
        if stopped() || lock.withLock({ stopMark }) { return finish(.refused(.stopped), span, start) }
        let target = prepared.target
        span.stage = .activate
        let t0 = clock.now
        span.repairs = repair(prepared.plan, pid: target.pid, bundleID: request.bundleID, inFlight: false)
        span.activateUs = micros(t0)
        span.focusChange = !span.repairs.isEmpty
        span.targetFrontUs = 0
        span.stage = .wait
        let wait = min(Duration.milliseconds(max(request.waitMs, 1)), limits.repairMaxWait)
        var outcome = BringForwardOutcome.timedOut
        polling: while t0.duration(to: clock.now) < wait {
            pause(min(limits.repairPoll, wait - t0.duration(to: clock.now)))
            if stopped() || lock.withLock({ stopMark }) {
                outcome = .refused(.stopped)
                break
            }
            if movedOn(from: target.pid) {
                outcome = .refused(.userSwitched)
                break
            }
            let remainingUs = micros(t0, until: wait)
            guard remainingUs >= 0 else { break }
            let timeout = min(limits.pollAXTimeout, Double(max(remainingUs / 3, 1)) / 1_000_000)
            switch Reach.reachableNow(
                pid: target.pid, bundleID: request.bundleID, launchDate: target.launchDate,
                workspace: workspace, ax: ax, axTimeout: timeout)
            {
            case .reachable:
                span.reachUs = micros(t0)
                outcome = .ok
                break polling
            case .gone:
                outcome = .failed(.targetQuit)
                break polling
            case .notYet: continue
            }
        }
        span.totalUs = micros(start)
        span.stage = .done
        return BringForwardReport(outcome: outcome, span: span)
    }

    /// The target says it isn't frontmost and a live `.regular` other app is: the user moved on.
    private func movedOn(from pid: Int32) -> Bool {
        guard activator.isFrontmost(pid: pid) == false, let front = activator.frontmost(), front != pid,
            let facts = activator.facts(pid: front), facts.pid == front
        else { return false }
        return facts.isUserApp
    }
}
