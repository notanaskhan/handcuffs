import Foundation
import HCInput
import HCStop

/// F032: what the client does on stop, between setting the HCStop latch and acknowledging.
///
/// Order (plan.md section 5.3): the latch is set first, synchronously (HCStop); then `onStop`, on
/// StopController's own queue (off the tap thread), releases the held ledger; then a failure count
/// is logged, if any; then `acknowledge` runs (F034 sends the wire `stop` there). `log` and
/// `acknowledge` run after `releaseAll()` has returned, never under the ledger lock. A release
/// failure never delays or blocks the acknowledgement.
public enum StopRelease {
    /// A ledger whose downs are sealed from the moment the stop latch is set.
    public static func ledger(
        sink: EventSink, latch: StopLatch,
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
    ) -> HeldLedger {
        HeldLedger(sink: sink, clock: clock, isStopped: { latch.isStopped })
    }

    /// The `onStop` to give `StopController`.
    public static func handler(
        ledger: HeldLedger, log: @escaping @Sendable (String) -> Void,
        acknowledge: @escaping @Sendable (StopReason) -> Void
    ) -> @Sendable (StopReason) -> Void {
        { reason in
            let report = ledger.releaseAll()
            if !report.failed.isEmpty { log(failureLine(count: report.failed.count)) }
            acknowledge(reason)
        }
    }

    /// One fixed line with a count only: keycodes could hint at what was typed.
    public static func failureLine(count: Int) -> String {
        count == 1
            ? "hc-client: stop: 1 held key or button could not be released"
            : "hc-client: stop: \(count) held keys or buttons could not be released"
    }
}
