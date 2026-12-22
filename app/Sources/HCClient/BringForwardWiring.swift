import Foundation
import HCBridge
import HCProtocol
import HCReach
import HCStop
import HCTicket

/// F052/F053: builds the client's bring-forward handler on the real backends (ADR 0024, ADR 0037).
///
/// The ladder's gates are the process's own: Live (`LiveArming`), the accepted arm id (`ArmTag`, shared with the
/// act path), the ticket verifier on the session key, the bring-forward's own replay window, the one focus
/// lease and hold slot, the sleep gap and Secure Event Input. Built only by `ClientApp`.
///
/// **Stop, disarm and exit.** `ClientApp` calls `abort()` in SessionGuard's after-release step (stop, peer loss,
/// error, signal) and its after-disarm step, on the guard queue: a bring step in flight is stopped and restored
/// (F052: restore ≤ 200 ms, settle ≤ 100 ms, front reads; about 1.1 s worst case per the F052 delta review), or
/// a hold is restored by the bounded restore step (≤ 650 ms, `ReleaseLimits.cap`). The two are exclusive (a hold
/// exists only after the bring step ended), so `leave()`'s exit is delayed by at most about 1.1 s; with nothing
/// in flight or held, `abort()` returns at once.
enum BringForwardWiring {
    struct Parts {
        let workspace: RealWorkspace
        let latch: StopLatch
        let arming: LiveArming
        let armTag: ArmTag
        let lease: FocusLease
        let hold: HoldSlot
        let sleepGap: SleepGap
        let onSleep: @Sendable () -> Void
        let privacy: PrivacyMirror
        let own: OwnApps
        /// fix-f053-activation D5: where each engine run's report goes (client-events.jsonl).
        let record: @Sendable (BringForwardReport) -> Void
        /// F185: the process's one task fence, shared with the act path.
        let fence: TaskFence
    }

    static func live(
        _ parts: Parts, send: @escaping HCBridge.HCClient.Sender, log: @escaping @Sendable (String) -> Void
    ) -> BringForwardService {
        let clock = ContinuousClock()
        let latch = parts.latch
        let own = parts.own
        let engine = BringForward(
            workspace: parts.workspace, ax: RealAXCounter(), activator: RealActivator(), clock: clock,
            pause: { step in clock.sleepSync(step) }, isStopped: { latch.isStopped },
            isOwn: { pid, bundleID in own.contains(pid: pid, bundleID: bundleID ?? "") },
            secureInput: { RealSecureInput.isOn() },
            // reach-any (ADR 0070): unhide, un-minimize and reopen the ticketed target; reopen only its trusted copy.
            windows: RealWindowRepair(trustedURL: { LaunchTrust.trustedURL(bundleID: $0) }))
        let verifier = TicketVerifier(keySource: { HCBridge.HCClient.ticketKey() })
        let sleepGap = parts.sleepGap
        let gates = BringForwardGates(
            latch: latch, arming: parts.arming, armTag: parts.armTag, replay: ReplayWindow(),
            lease: parts.lease, hold: parts.hold, verify: { verifier.verify($0) },
            nowNs: { Int64(clamping: DispatchTime.now().uptimeNanoseconds) }, slept: { sleepGap.slept() },
            onSleep: parts.onSleep, secureInput: { RealSecureInput.isOn() }, onReport: parts.record,
            fence: parts.fence)
        return BringForwardService(
            runner: engine, gates: gates, privacy: parts.privacy, own: own,
            send: { message in
                if !send(message) { log("handcuffs client: the bring-forward reply could not be sent") }
            })
    }
}

extension ContinuousClock {
    /// A blocking sleep for the engine's polls (it runs on the bring-forward queue, never the main thread).
    fileprivate func sleepSync(_ duration: Duration) {
        let seconds = Double(duration.components.seconds) + Double(duration.components.attoseconds) / 1e18
        Thread.sleep(forTimeInterval: seconds)
    }
}
