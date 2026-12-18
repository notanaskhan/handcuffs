import Darwin
import Dispatch
import Foundation
import HCBridge
import HCInput
import HCProtocol
import HCStop

/// Every way a client session ends goes through here (F033, docs/sprints/F033.md): brain disconnect,
/// missed brain heartbeats, a handler error, SIGTERM/SIGINT/SIGHUP, any other exit, and a `stopped` the
/// brain sent on its own.
///
/// `stop(reason)`:
/// 1. sets the HCStop latch, synchronously on the caller's thread (from here every ledger down is
///    `.sealed` and every act is refused);
/// 2. then, on the guard queue, `releaseAll()` (seals, posts the ups last in first out);
/// 3. then logs one fixed line for the trigger (none for the brain's clean EOF, see `peerLost`), plus the
///    count-only failure line if any up failed;
/// 4. then, for a reason with a wire source (`.signal`, `.doubleEsc`, `.manual`, `.tapLost`), tells the brain
///    (`tell`: the acknowledger's `stop`).
/// Only the call that sets the latch does 2–4, so the line and the `stop` go out at most once.
///
/// `leave(code)`: `stop`, then on the guard queue (so the release above has finished): `releaseAll()`
/// again (idempotent); if anything is still held, one retry 50 ms later; then the session is closed and
/// `exit(code)` runs. Only the first `leave` exits; whatever is still held stays in the held-input file
/// for the next start.
///
/// Neither may be called on the guard queue (it would deadlock or reorder): the bridge callback queue, the
/// signal queue and the observe queue are each distinct from it.
///
/// F036 (ADR 0030): with a `LiveArming`, every `stop` and `latched` ends Live first (before the latch), so
/// every session end disarms: gesture, button, peer loss of any kind, missed heartbeats, error, signal, a
/// brain `stopped`, exit and a lost tap. `disarmed()` (the brain's `disarm`, or a failed `armed` reply) ends
/// Live and releases the ledger without the latch. A release that leaves anything held is retried once more
/// `retryDelay` later on the guard queue (F032 security review), unless the session has exited by then.
public final class SessionGuard: @unchecked Sendable {
    public static let queueLabel = "handcuffs.guard"
    public static let retryDelay: TimeInterval = 0.05

    public let queue = DispatchQueue(label: queueLabel, qos: .userInteractive)
    public let latch: StopLatch
    private let ledger: HeldLedger
    private let log: @Sendable (String) -> Void
    private let tell: @Sendable (StopReason) -> Void
    private let exit: @Sendable (Int32) -> Void
    private let pause: @Sendable (TimeInterval) -> Void
    private let arming: LiveArming?
    /// Tests replace the delayed retry's timer; nil is `queue.asyncAfter`.
    private let schedule: (@Sendable (TimeInterval, @escaping @Sendable () -> Void) -> Void)?
    private let lock = NSLock()
    private var close: (@Sendable () -> Void)?
    /// F065: run after the held keys are released, on the guard queue (the AX flag release). F069: a list,
    /// run in the order attached (each `attach` appends; nothing replaces an earlier step).
    private var afterRelease: [@Sendable (StopReason) -> Void] = []
    /// F053: run after `disarmed()`'s release, on the guard queue (a held bring-forward is restored). With
    /// `afterRelease`, every end of Live reaches the hold: stops of every kind, peer loss, exit, and disarm.
    private var afterDisarm: [@Sendable () -> Void] = []
    /// F069 (contract Rev 2.1 § R2.1.1): run synchronously on the caller's thread at the top of `stop`,
    /// `latched` and `disarmed`, before any guard-queue work (the overlay's hide). Never block.
    private var firstHooks: [@Sendable () -> Void] = []
    /// Set (under `lock`) by whichever path schedules the one release: `stop` when its own trigger wins,
    /// or `latched` for a latch StopController set (F035).
    private var releaseScheduled = false
    /// Set (under `lock`) when the brain closed the connection cleanly (EOF): the `.peerLost` line is skipped.
    private var quietPeerLost = false
    /// Touched only on `queue`.
    private var exited = false

    public init(
        latch: StopLatch, ledger: HeldLedger, log: @escaping @Sendable (String) -> Void,
        tell: @escaping @Sendable (StopReason) -> Void, exit: @escaping @Sendable (Int32) -> Void,
        pause: @escaping @Sendable (TimeInterval) -> Void = { Thread.sleep(forTimeInterval: $0) },
        arming: LiveArming? = nil,
        schedule: (@Sendable (TimeInterval, @escaping @Sendable () -> Void) -> Void)? = nil
    ) {
        self.latch = latch
        self.ledger = ledger
        self.log = log
        self.tell = tell
        self.exit = exit
        self.pause = pause
        self.arming = arming
        self.schedule = schedule
    }

    /// The session's close (from `SessionHandlers.onStarted`).
    public func attach(close: @escaping @Sendable () -> Void) {
        lock.withLock { self.close = close }
    }

    /// F065: a step after every release, on the guard queue: last in `release`, and in `leave` after the
    /// ledger's release and retry, before the close and the exit. Held keys first, AX flags second.
    public func attach(afterRelease: @escaping @Sendable (StopReason) -> Void) {
        lock.withLock { self.afterRelease.append(afterRelease) }
    }

    /// F053: a step after every `disarmed()` release, on the guard queue (skipped once `leave` has exited).
    public func attach(afterDisarm: @escaping @Sendable () -> Void) {
        lock.withLock { self.afterDisarm.append(afterDisarm) }
    }

    /// F069: a step that runs first, on the caller's thread, for every `stop`, `latched` and `disarmed`
    /// (so also every `leave` and `peerLost`). It must not block or call back into a wait on the guard.
    public func attach(first: @escaping @Sendable () -> Void) {
        lock.withLock { self.firstHooks.append(first) }
    }

    /// Copied under the lock, run outside it (a hook may call into the guard).
    private func runFirst() {
        for hook in lock.withLock({ firstHooks }) { hook() }
    }

    private func runAfterRelease(_ reason: StopReason) {
        for hook in lock.withLock({ afterRelease }) { hook(reason) }
    }

    public func stop(_ reason: StopReason) {
        dispatchPrecondition(condition: .notOnQueue(queue))
        arming?.end()  // F036: first, whatever set the latch
        runFirst()  // F069: the overlay hides before any release
        guard latch.trigger(reason: reason) else { return }
        lock.withLock { releaseScheduled = true }
        queue.async { self.release(reason) }
    }

    /// F035: the latch was already set for `reason` by someone else (StopController, on the tap thread, for
    /// the double-Esc), so `stop` would do nothing. Runs steps 2–4 and the after-release step once, on the
    /// guard queue: only if the latch's reason is `reason`, no release was scheduled yet, and `leave` hasn't
    /// exited.
    public func latched(_ reason: StopReason) {
        dispatchPrecondition(condition: .notOnQueue(queue))
        arming?.end()  // F036: the gesture ends Live too
        runFirst()
        guard latch.reason == reason else { return }
        let first = lock.withLock {
            defer { releaseScheduled = true }
            return !releaseScheduled
        }
        guard first else { return }
        queue.async {
            guard !self.exited else { return }
            self.release(reason)
        }
    }

    public func leave(_ code: Int32, reason: StopReason = .exit) {
        dispatchPrecondition(condition: .notOnQueue(queue))
        stop(reason)
        queue.sync {
            guard !exited else { return }
            exited = true
            var report = ledger.releaseAll()
            if !report.failed.isEmpty {
                pause(Self.retryDelay)
                report = ledger.releaseAll()
                if !report.failed.isEmpty { log(StopRelease.failureLine(count: report.failed.count)) }
            }
            runAfterRelease(reason)
            lock.withLock { close }?()
            exit(code)
        }
    }

    /// The bridge's `onPeerLost`: stop, release and exit 0. A plain EOF is how the brain ends every session
    /// (it closes the socket first and SIGTERMs only as a fallback), so its `peerLost` line is not printed;
    /// the release, the failure line and the after-release step are unchanged. Every other loss prints it.
    public func peerLost(_ lost: PeerLostReason) {
        if lost == .eof { lock.withLock { quietPeerLost = true } }
        leave(0, reason: Self.reason(for: lost))
    }

    /// Wraps a message handler: a brain-initiated `stopped` stops first; a thrown error stops, releases,
    /// closes the session and exits `ClientExit.exitStoppedOnError`.
    public func dispatch(_ handler: @escaping @Sendable (HCMessage) throws -> Void)
        -> @Sendable (HCMessage) -> Void
    {
        { message in
            if case .stopped = message.body { self.stop(.brainStopped) }
            do {
                try handler(message)
            } catch {
                self.leave(ClientExit.exitStoppedOnError, reason: .error)
            }
        }
    }

    /// F036: Live ended without a stop (the brain's `disarm`, or the `armed` reply could not be sent): end
    /// Live, then on the guard queue release the ledger (sealed: no down posts again in this process), one
    /// fixed line, and the delayed retry. No latch, no wire `stop`, the AX flag lease untouched.
    public func disarmed() {
        dispatchPrecondition(condition: .notOnQueue(queue))
        arming?.end()
        runFirst()
        queue.async {
            guard !self.exited else { return }
            let report = self.ledger.releaseAll()
            self.log(Self.liveEndedLine)
            if !report.failed.isEmpty {
                self.log(StopRelease.failureLine(count: report.failed.count))
                self.retryLater()
            }
            for hook in self.lock.withLock({ self.afterDisarm }) { hook() }
        }
    }

    public static let liveEndedLine = "hc-client: Live ended"

    /// On the guard queue: one more `releaseAll()` after `retryDelay`, unless the session exited meanwhile.
    private func retryLater() {
        let work: @Sendable () -> Void = {
            self.queue.async {
                guard !self.exited else { return }
                _ = self.ledger.releaseAll()
            }
        }
        if let schedule {
            schedule(Self.retryDelay, work)
        } else {
            queue.asyncAfter(deadline: .now() + Self.retryDelay, execute: work)
        }
    }

    private func release(_ reason: StopReason) {
        let report = ledger.releaseAll()
        if !(reason == .peerLost && lock.withLock({ quietPeerLost })) { log(Self.line(for: reason)) }
        if !report.failed.isEmpty {
            log(StopRelease.failureLine(count: report.failed.count))
            retryLater()
        }
        if Self.wireSource(for: reason) != nil { tell(reason) }
        runAfterRelease(reason)
    }

    public static func reason(for lost: PeerLostReason) -> StopReason {
        lost == .heartbeatMissed ? .heartbeatMissed : .peerLost
    }

    /// The wire `stop` source for a reason (F035: one table, `StopRelease.source`): the gesture, the button,
    /// a signal and a lost tap are told; a peer loss can't be; an error or exit is told by the close; a
    /// brain-initiated `stopped` needs no reply.
    public static func wireSource(for reason: StopReason) -> StopSource? {
        StopRelease.source(for: reason)
    }

    /// One fixed line per trigger, with nothing from the peer in it.
    public static func line(for reason: StopReason) -> String {
        switch reason {
        case .doubleEsc, .manual: "hc-client: stopped"
        case .peerLost: "hc-client: stopped: lost the brain connection"
        case .heartbeatMissed: "hc-client: stopped: brain heartbeats missed"
        case .error: "hc-client: stopped: internal error"
        case .signal: "hc-client: stopped: signal"
        case .brainStopped: "hc-client: stopped by the brain"
        case .exit: "hc-client: stopped: exiting"
        case .tapLost: "hc-client: stopped: the stop gesture stopped working"
        case .sleep: "hc-client: stopped: the Mac slept"
        case .quitEvent: "hc-client: stopped: asked to quit"
        }
    }
}
