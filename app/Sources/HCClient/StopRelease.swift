import Dispatch
import Foundation
import HCInput
import HCProtocol
import HCStop

/// F032: what the client does on stop, between setting the HCStop latch and acknowledging.
///
/// Order (plan.md section 5.3): the latch is set first, synchronously (HCStop); then `onStop`, on
/// StopController's own queue (off the tap thread), releases the held ledger; then a failure count
/// is logged, if any; then `acknowledge` runs (F034 sends the wire `stop` there). `log` and
/// `acknowledge` run after `releaseAll()` has returned, never under the ledger lock. A release
/// failure never delays or blocks the acknowledgement.
///
/// F034: `acknowledger(send:log:)` is the `acknowledge` to pass: it sends the wire `stop` (agent
/// `agt_session`; double-Esc → `gesture`, manual → `button`). A failed send logs one fixed line and is not
/// retried: the local stop (latch set, ledger released) already happened, and a lost brain is a stop on its
/// own side (peer_lost). F035: `ClientApp` builds `StopController` (through `StopTapMonitor`) with this
/// handler, whose `acknowledge` is `SessionGuard.latched`; the guard's `tell` is the acknowledger.
public enum StopRelease {
    /// A ledger whose downs are sealed from the moment the stop latch is set.
    /// F033: `journal` is the client's held-input file (write-ahead; Live only).
    /// F064: `processStart` is `ProcessFacts.processStart(pid:)` in the client (G-K1): ups go only to the process
    /// instance that got the down.
    public static func ledger(
        sink: EventSink, latch: StopLatch, processStart: @escaping @Sendable (Int32) -> ProcessStart,
        clock: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        journal: LedgerJournal = NoJournal(), isLive: (@Sendable () -> Bool)? = nil
    ) -> HeldLedger {
        // F049 security review LOW 6: with `isLive`, a down after Live ended is refused too (a disarm that lands
        // between the act path's last check and the post).
        HeldLedger(
            sink: sink, processStart: processStart, clock: clock,
            isStopped: { latch.isStopped || isLive.map { !$0() } == true },
            journal: journal)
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

    /// The `acknowledge` closure for `handler`: tells the brain with a wire `stop`. Never blocks or throws.
    public static func acknowledger(
        send: @escaping @Sendable (HCMessage) -> Bool, log: @escaping @Sendable (String) -> Void,
        clock: @escaping @Sendable () -> Int64 = { Int64(clamping: DispatchTime.now().uptimeNanoseconds) }
    ) -> @Sendable (StopReason) -> Void {
        { reason in
            guard let source = source(for: reason) else { return }
            if !send(HCMessage.stop(tsNs: clock(), source: source)) { log(notSentLine) }
        }
    }

    /// The wire source for a local stop reason; nil for the F033 session-end reasons the brain learns of
    /// otherwise (a lost peer can't be told; an error, exit or missed heartbeat closes the socket, which is
    /// the brain's `peer_lost`; a brain-initiated `stopped` needs no reply).
    public static func source(for reason: StopReason) -> StopSource? {
        switch reason {
        case .doubleEsc: .gesture
        case .manual: .button
        case .signal, .quitEvent: .signal
        case .tapLost: .permissionLost
        case .peerLost, .heartbeatMissed, .error, .brainStopped, .exit, .sleep: nil
        }
    }

    /// The one line logged when the wire `stop` could not be sent.
    public static let notSentLine = "hc-client: stop: the brain could not be told; stopped locally"

    /// One fixed line with a count only: keycodes could hint at what was typed.
    public static func failureLine(count: Int) -> String {
        count == 1
            ? "hc-client: stop: 1 held key or button could not be released"
            : "hc-client: stop: \(count) held keys or buttons could not be released"
    }
}
