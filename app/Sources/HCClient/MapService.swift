import Dispatch
import Foundation
import HCAccess
import HCCapture
import HCProtocol

/// Live map service (protocol v1.25): answers `map` with the front app's map and runs `input` steps of member
/// `map_act` (checked by `CuChecks` like every computer-use input, then `MapActor`). Both run on the target
/// app's own serial queue (`MapStore.queue`). Nothing from the page is logged.
public final class MapService: @unchecked Sendable {
    let store: MapStore
    let checks: CuChecks
    let input: CuInput
    let actor: MapActor
    let send: @Sendable (HCMessage) -> Void
    let nowMs: @Sendable () -> Int
    /// ADR 0082: Chromium's fuller tree (pass C needs it: clickable divs list AXPress only with it on).
    var webFlag: CuWebFlag?
    var world: CuWorld { checks.world }

    init(
        store: MapStore, checks: CuChecks, input: CuInput, actor: MapActor,
        nowMs: @escaping @Sendable () -> Int, send: @escaping @Sendable (HCMessage) -> Void
    ) {
        self.store = store
        self.checks = checks
        self.input = input
        self.actor = actor
        self.nowMs = nowMs
        self.send = send
    }

    func reply(_ request: HCMessage, _ body: HCBody) {
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        send(HCMessage(id: HCMessage.makeID(), agent: request.agent, tsNs: tsNs, body: body))
    }

    public func handle(_ message: HCMessage) {
        switch message.body {
        case .map(let body):
            let app: CuApp
            switch mapTarget(message.id) {
            case .refused(let body):
                reply(message, .mapResult(body))
                return
            case .app(let front): app = front
            }
            store.queue(app.pid).async {
                self.reply(message, .mapResult(self.map(message.id, body, app: app, agent: message.agent)))
            }
        case .input(let body) where body.member == .mapAct:
            let pid = body.app.pid.flatMap { Int32(exactly: $0) } ?? -1
            store.queue(pid).async { self.reply(message, .inputResult(self.act(message, body))) }
        default:
            return
        }
    }

    /// The front app, or the refusal (stopped, Private mode, our own or an excluded app, a private window).
    enum Target {
        case app(CuApp)
        case refused(MapResultBody)
    }

    func mapTarget(_ id: String) -> Target {
        func refused(_ why: MapRefusal) -> Target {
            .refused(MapResultBody(replyTo: id, status: .refused, reason: why))
        }
        if checks.latch.isStopped { return refused(.stopped) }
        if world.privateMode() { return refused(.privateMode) }
        guard let front = world.frontApp() else { return refused(.failed) }
        if let bundle = front.bundleID, CaptureExclusions.excluded(bundle) { return refused(.deniedApp) }
        if world.isOwn(front.pid, front.bundleID) { return refused(.deniedApp) }
        if world.privateWindow(front.pid) { return refused(.privateWindow) }
        return .app(front)
    }

    func map(_ id: String, _ body: MapBody, app: CuApp, agent: String) -> MapResultBody {
        // pass C needs Chromium's fuller tree; an Electron app's page has no tree at all without its flag
        webFlag?.prepare(agent: agent, pid: app.pid, chromium: body.boxes)
        guard
            let snap = store.build(
                pid: app.pid, text: body.text, boxes: body.boxes, lists: body.lists, beyond: body.beyond,
                menus: body.menus, extra: MapExtra(plain: body.plain, also: body.also))
        else {
            return MapResultBody(replyTo: id, status: .refused, reason: .failed)
        }
        store.watch(app.pid)
        let status: MapStatus =
            switch snap.readiness {
            case .ready: .ok
            case .notReady: .notReady
            case .noWebContent: .noWebContent
            }
        return MapResultBody(
            replyTo: id, status: status, mapVersion: snap.version,
            fingerprint: MapFingerprint.text(snap.fingerprint),
            app: AppTarget(bundleId: app.bundleID ?? "unknown", pid: Int(app.pid)),
            site: CuService.site(snap.url),
            title: snap.title.flatMap { MapReader.clean($0, max: 200) },
            stale: snap.stale,
            truncated: snap.truncated, ms: min(600_000, max(0, snap.ms)),
            elements: snap.elements.prefix(MapReader.limit).map(\.body),
            groups: snap.groups.prefix(MapReader.groupLimit).map(\.body),
            texts: snap.texts.prefix(MapReader.textLimit).map(\.body),
            view: status == .ok ? snap.visible.map(Self.view) : nil)
    }

    static func view(_ r: AXRect) -> MapViewBody {
        func c(_ v: Double) -> Int { v.isFinite ? Int(max(-100_000, min(100_000, v.rounded()))) : 0 }
        return MapViewBody(x: c(r.x), y: c(r.y), w: max(0, c(r.width)), h: max(0, c(r.height)))
    }

    func act(_ message: HCMessage, _ body: InputBody) -> InputResultBody {
        let start = nowMs()
        guard let args = body.args.map else {
            return InputResultBody(actionId: body.actionId, status: .refused, reason: .unsupported, ms: nil)
        }
        switch checks.run(message, body) {
        case .failure(let reason):
            return InputResultBody(actionId: body.actionId, status: .refused, reason: reason, ms: nil)
        case .success(let passed):
            let done = actor.run(passed, args)
            let ms = min(600_000, max(0, nowMs() - start))
            return InputResultBody(
                actionId: body.actionId, status: done.status, reason: done.reason, ms: ms, map: done.outcome)
        }
    }
}
