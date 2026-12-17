import Darwin
import Foundation
import HCAccess
import HCBridge
import HCInput
import HCProtocol
import HCReach
import HCStop

/// The `hc-client` program (F029): the bridge session from HCBridge plus the observe handler, on the real
/// read-only backends (RealWorkspace, RealAXCounter, RealAXBackend). Nothing is built before the token is
/// taken: `HCBridge.HCClient.main` calls the factory after that.
/// F034: the client's one `StopLatch` is built here and stops observe walks; F035 hands the same latch to
/// `StopController` (with `StopRelease.handler(..., acknowledge: StopRelease.acknowledger(...))`).
///
/// F033, in this order, before the bridge connects: the one latch, ledger (journaled to this client's
/// held-input file, Live only) and `SessionGuard`; the exit signals; then the release replay of any held
/// keys an earlier client left. Every session end then goes through the guard: the brain's `onPeerLost`,
/// a handler error, a signal and the observe `terminate`.
public enum ClientApp {
    public static func main() -> Never {
        HCBridge.HCClient.main(handlers: { send in
            let environment = ProcessInfo.processInfo.environment
            let log: @Sendable (String) -> Void = { fputs($0 + "\n", stderr) }
            let workspace = RealWorkspace()
            let lookup = WorkspaceIdentity(workspace)
            let identity: @Sendable (Int32) -> AppIdentity? = { lookup.identity($0) }
            let store = HeldInputStore(
                directory: (SocketPath.resolve() as NSString).deletingLastPathComponent)
            let me = getpid()
            let writer = HeldInputContents.Writer(pid: me, startMs: ProcessFacts.startMillis(pid: me) ?? 0)
            // Live is armed by F036; until then no down can be journaled, so none is posted.
            let journal = HeldInputJournal(
                store: store, name: HeldInputStore.name(pid: me), writer: writer, isLive: { false },
                identity: identity)
            let sink = RealEventSink()
            let latch = StopLatch()
            let ledger = StopRelease.ledger(sink: sink, latch: latch, journal: journal)
            let sessionGuard = SessionGuard(
                latch: latch, ledger: ledger, log: log,
                tell: StopRelease.acknowledger(send: send, log: log),
                exit: { code in Darwin.exit(code) })
            ExitSignals.install { signal in
                sessionGuard.leave(ExitSignals.exitCode(signal), reason: .signal)
            }
            CrashReplay.run(
                CrashReplay.Context(
                    store: store, processStart: { ProcessFacts.startMillis(pid: $0) }, identity: identity,
                    sink: sink, log: log,
                    record: {
                        ClientEventLog(directory: ClientEventLog.defaultDirectory(environment: environment))
                            .record($0)
                    }),
                enabled: CrashReplay.enabled(environment: environment))
            let service = ObserveService(
                workspace: workspace, counter: RealAXCounter(), backend: RealAXBackend(),
                clock: ContinuousClock(),
                send: { message in
                    if !send(message) {
                        fputs("handcuffs client: the observation could not be sent\n", stderr)
                    }
                },
                terminate: { code in sessionGuard.leave(code) },
                privateMode: PrivateLatch(environment: environment),
                refused: { fputs("handcuffs client: observe refused (private mode)\n", stderr) },
                isStopped: { latch.isStopped },
                stopped: { fputs("handcuffs client: observe not sent (stopped)\n", stderr) })
            return SessionHandlers(
                onMessage: sessionGuard.dispatch { message in service.handle(message) },
                onPeerLost: { reason in sessionGuard.peerLost(reason) },
                onStarted: { close in sessionGuard.attach(close: close) })
        })
    }
}
