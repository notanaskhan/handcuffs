import Darwin
import Foundation
import HCAccess
import HCBridge
import HCProtocol
import HCReach
import HCStop

/// The `hc-client` program (F029): the bridge session from HCBridge plus the observe handler, on the real
/// read-only backends (RealWorkspace, RealAXCounter, RealAXBackend). Nothing is built before the token is
/// taken: `HCBridge.HCClient.main` calls the factory after that.
/// F034: the client's one `StopLatch` is built here and stops observe walks; F035 hands the same latch to
/// `StopController` (with `StopRelease.handler(..., acknowledge: StopRelease.acknowledger(...))`).
public enum ClientApp {
    public static func main() -> Never {
        HCBridge.HCClient.main(handlers: { send in
            let latch = StopLatch()
            let service = ObserveService(
                workspace: RealWorkspace(), counter: RealAXCounter(), backend: RealAXBackend(),
                clock: ContinuousClock(),
                send: { message in
                    if !send(message) {
                        fputs("handcuffs client: the observation could not be sent\n", stderr)
                    }
                },
                terminate: { code in exit(code) },
                privateMode: PrivateLatch(environment: ProcessInfo.processInfo.environment),
                refused: { fputs("handcuffs client: observe refused (private mode)\n", stderr) },
                isStopped: { latch.isStopped },
                stopped: { fputs("handcuffs client: observe not sent (stopped)\n", stderr) })
            return { message in service.handle(message) }
        })
    }
}
