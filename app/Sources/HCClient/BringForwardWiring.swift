import Foundation
import HCBridge
import HCProtocol
import HCReach
import HCStop

/// F052: builds the client's bring-forward handler on the real backends (ADR 0024).
///
/// **Fail closed until Live arming lands.** `isArmed` is the constant false (F036 replaces it with the armed
/// state) and `verify` is the constant `.badTicket` (F049 wires `TicketVerifier` when HCClient gains
/// HCTicket). So today every `bring_forward` is answered `refused not_armed` and nothing is activated.
///
/// **Stop and exit.** `ClientApp` calls `abort()` in SessionGuard's after-release step, on the guard queue,
/// so a stop, peer loss, error or signal exit puts the user back before the process goes. That restore
/// (≤ 200 ms) plus settle (≤ 100 ms) and one 50 ms frontmost read can delay `leave()`'s exit by up to about
/// 350 ms when a bring-forward is in flight; with nothing in flight `abort()` returns at once.
enum BringForwardWiring {
    static func live(
        workspace: RealWorkspace, latch: StopLatch, privacy: PrivacyMirror, own: OwnApps,
        send: @escaping HCBridge.HCClient.Sender, log: @escaping @Sendable (String) -> Void
    ) -> BringForwardService {
        let clock = ContinuousClock()
        let engine = BringForward(
            workspace: workspace, ax: RealAXCounter(), activator: RealActivator(), clock: clock,
            pause: { step in clock.sleepSync(step) }, isStopped: { latch.isStopped },
            isOwn: { pid, bundleID in own.contains(pid: pid, bundleID: bundleID ?? "") })
        return make(
            runner: engine, isStopped: { latch.isStopped }, privacy: privacy, own: own,
            send: { message in
                if !send(message) { log("handcuffs client: the bring-forward reply could not be sent") }
            })
    }

    /// The service around any engine, with the fail-closed gates. Tests pass a scripted runner.
    static func make(
        runner: any BringForwardRunner, isStopped: @escaping @Sendable () -> Bool, privacy: PrivacyMirror,
        own: OwnApps, send: @escaping @Sendable (HCMessage) -> Void
    ) -> BringForwardService {
        BringForwardService(
            runner: runner, isStopped: isStopped, isArmed: isArmed, verify: verify, privacy: privacy,
            own: own,
            send: send)
    }

    /// Until F036: never armed.
    @Sendable static func isArmed() -> Bool { false }

    /// Until F049: no ticket verifies.
    @Sendable static func verify(_ message: HCMessage) -> RefusalReason? { .badTicket }
}

extension ContinuousClock {
    /// A blocking sleep for the engine's polls (it runs on the bring-forward queue, never the main thread).
    fileprivate func sleepSync(_ duration: Duration) {
        let seconds = Double(duration.components.seconds) + Double(duration.components.attoseconds) / 1e18
        Thread.sleep(forTimeInterval: seconds)
    }
}
