import Dispatch
import HCOverlay
import HCStop

/// F069 (docs/sprints/F069.md Rev 2 R2.1-R2.3, Rev 2.1 R2.1.1/R2.1.3; ADR 0049): how the character cursor joins
/// the client's stop paths. Called once by `ClientApp`, before the stop tap starts and before the signal
/// handlers are installed, so no trigger can come first.
enum ClientWiring {
    /// Hide first, everywhere:
    /// - the latch's trigger observer: whoever sets the latch (the tap thread for double Esc, the Stop lines,
    ///   `stop`, `leave`), right after it is set, outside the latch's lock. It may run inside the tap's
    ///   callback, so its body is `hideAll()` and nothing else (guardrail G-O12);
    /// - the guard's first hook: the top of `stop`, `latched` and `disarmed`, before any guard-queue work;
    /// - after every release and every disarm (idempotent backups).
    static func overlay(_ overlay: any OverlayHiding, latch: StopLatch, sessionGuard: SessionGuard) {
        latch.onTrigger { _ in overlay.hideAll() }
        sessionGuard.attach(first: { overlay.hideAll() })
        sessionGuard.attach(afterRelease: { _ in overlay.hideAll() })
        sessionGuard.attach(afterDisarm: { overlay.hideAll() })
    }

    /// R2.3: the app delegate's quit goes through the guard (stop, release, close, exit 6), off the main thread
    /// (main is AppKit's; `leave` must never run on the guard queue). It stops as a signal does: a quit Apple
    /// Event is the system asking the process to end, and the `.signal` reason tells the brain (`stop{signal}`)
    /// before the session closes, so `hc run` and an app tree both report a stop, never a lost client.
    static func quit(
        _ sessionGuard: SessionGuard, queue: DispatchQueue = .global(qos: .userInitiated)
    ) -> @Sendable () -> Void {
        { queue.async { sessionGuard.leave(ClientExit.quitEvent, reason: .signal) } }
    }
}
