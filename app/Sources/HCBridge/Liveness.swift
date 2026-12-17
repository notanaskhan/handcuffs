import Dispatch

/// F033: the brain heartbeat watchdog (plan § 3, "2 missed → peer lost → client stops + releases").
///
/// - `lastPeerBeat` is set on the bridge queue at `hello_ok` and whenever a brain `heartbeat` line is
///   decoded there (before the callback queue, so a slow `onMessage` consumer never looks like a silent
///   brain). Only `heartbeat` counts: other traffic doesn't prove the brain's heartbeat loop is alive.
/// - The watchdog sleeps on `options.clock` until `lastPeerBeat + peerTimeout`. When it expires it first
///   drains whatever is readable on the socket (a stalled bridge queue may have beats waiting), then
///   rechecks, and only then ends the session with `.heartbeatMissed`. The boundary is inclusive: exactly
///   `peerTimeout` of silence is a loss.
/// - A brain that is truly silent for `peerTimeout` ends the session; so does a Mac that sleeps longer
///   than that (the production clock counts sleep), which ends Live on the safe side.
extension Bridge {
    /// Starts the watchdog. On the bridge queue, at `hello_ok`.
    func startWatchdog() {
        dispatchPrecondition(condition: .onQueue(queue))
        lastPeerBeat = options.clock.now
        let clock = options.clock
        let first = lastPeerBeat + options.peerTimeout
        timers.append(
            Task { [weak self] in
                var deadline = first
                while !Task.isCancelled {
                    await clock.sleep(until: deadline)
                    guard !Task.isCancelled, let bridge = self else { return }
                    let next = await withCheckedContinuation {
                        (continuation: CheckedContinuation<Duration?, Never>) in
                        bridge.queue.async { continuation.resume(returning: bridge.watchdogCheck()) }
                    }
                    guard let next else { return }
                    deadline = next
                }
            })
    }

    /// On the bridge queue: nil when the session is over (or just ended), else the next deadline.
    func watchdogCheck() -> Duration? {
        guard case .connected = state else { return nil }
        if expired { drainReadable() }
        guard case .connected = state else { return nil }
        if expired {
            fail(.heartbeatMissed, .closed)
            return nil
        }
        return lastPeerBeat + options.peerTimeout
    }

    private var expired: Bool { options.clock.now - lastPeerBeat >= options.peerTimeout }

    /// Reads until the socket has nothing more (EAGAIN), the session ends, or `maxDrainReads` reads
    /// (64 KiB each) were taken this wake, so a peer that never stops talking can't hold the check.
    private func drainReadable() {
        var reads = 0
        while reads < Self.maxDrainReads, readAvailable() { reads += 1 }
    }
}
