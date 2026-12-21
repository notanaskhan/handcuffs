import Dispatch
import Foundation
import HCProtocol

/// The Private mode latch as the apps handler reaches it (F191 Rev 1 R2): `ObserveService` owns the latch and
/// touches it only on its observe queue; these two calls are tiny `queue.sync` hops onto that queue.
public protocol AppsLatch: Sendable {
    /// Applies the same transition `observe` uses for a named private app (`off` + app → `app`, a bad id →
    /// `invalid`), updates the privacy mirror and returns the state.
    func appsLatch(privateApp: String?) -> PrivateLatch.State
    /// The state, read-only.
    func latchState() -> PrivateLatch.State
}

/// The client's `apps` handler (F191 D5, ADR 0061). Per request, on its own serial queue (never the observe or
/// act queue, so a listing never delays an observe or an act, I8):
/// 1. hop 1: `latch.appsLatch(privateApp:)`; anything but `off` replies `refused / private_mode` with no
///    lister, bundle reader or running-app call (I1);
/// 2. the catalog (`AppCatalogBuilder`, its cache reused across requests on this queue);
/// 3. hop 2: `latch.latchState()`; if Private mode latched meanwhile, the listing is dropped and the reply is
///    the refusal.
/// The reply carries the request's agent and `reply_to` = the request's id. A stopped client sends nothing.
/// The log line holds counts and `list_us` only, never a name or a bundle id (D15). It never touches
/// `ActWorld`, the input poster, the launcher or `NSWorkspace.open*` (read-only, Rehearsal and Live alike).
public final class AppsService: @unchecked Sendable {
    public static let queueLabel = "handcuffs.apps"
    public static let queueKey = DispatchSpecificKey<String>()
    public static let refusedLine = "handcuffs client: apps refused (private mode)"

    public let queue: DispatchQueue
    private let builder: AppCatalogBuilder
    private let latch: AppsLatch
    private let send: @Sendable (HCMessage) -> Void
    private let log: @Sendable (String) -> Void
    private let isStopped: @Sendable () -> Bool
    private let nowNs: @Sendable () -> UInt64

    public init(
        builder: AppCatalogBuilder, latch: AppsLatch, send: @escaping @Sendable (HCMessage) -> Void,
        log: @escaping @Sendable (String) -> Void = { _ in },
        isStopped: @escaping @Sendable () -> Bool = { false },
        nowNs: @escaping @Sendable () -> UInt64 = { DispatchTime.now().uptimeNanoseconds }
    ) {
        let queue = DispatchQueue(label: Self.queueLabel, qos: .userInitiated)
        queue.setSpecific(key: Self.queueKey, value: Self.queueLabel)
        self.queue = queue
        self.builder = builder
        self.latch = latch
        self.send = send
        self.log = log
        self.isStopped = isStopped
        self.nowNs = nowNs
    }

    /// The bridge's `onMessage`: hands `apps` requests to the apps queue; ignores everything else.
    public func handle(_ message: HCMessage) {
        guard case .apps(let body) = message.body, message.agent != HCMessage.sessionAgent else { return }
        let (agent, id) = (message.agent, message.id)
        queue.async { self.respond(to: body, agent: agent, replyTo: id) }
    }

    private func respond(to request: AppsBody, agent: String, replyTo: String) {
        dispatchPrecondition(condition: .onQueue(queue))
        guard !isStopped() else { return }
        guard latch.appsLatch(privateApp: request.privateApp) == .off else {
            return reply(.refused(replyTo: replyTo), agent: agent)
        }
        let start = nowNs()
        let result = builder.build()
        let micros = (nowNs() &- start) / 1_000
        guard latch.latchState() == .off else { return reply(.refused(replyTo: replyTo), agent: agent) }
        guard !isStopped() else { return }
        let count = result.entries.count
        log("handcuffs client: apps listed count=\(count) truncated=\(result.truncated) list_us=\(micros)")
        reply(
            AppsResultBody(
                replyTo: replyTo, status: .listed, reason: nil, truncated: result.truncated,
                apps: result.entries),
            agent: agent)
    }

    private func reply(_ body: AppsResultBody, agent: String) {
        if body.status == .refused { log(Self.refusedLine) }
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        send(.appsResult(tsNs: tsNs, agent: agent, body: body))
    }
}
