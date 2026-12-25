import CoreGraphics
import Dispatch
import Foundation
import HCAccess
import HCCapture
import HCInput
import HCProtocol
import HCStop

/// vision-core (ADR 0073, protocol v1.15): the client's half of the computer-use loop. One answer per request,
/// carrying the request's own agent; nothing from the screen is logged.
///
/// - `screen`: refused when stopped, in Private mode, without Screen Recording, or when the front app is one
///   that is never captured (handcuffs, password managers, hard-deny system apps); else the main display at the
///   fixed shot size, every excluded app's windows (our overlay, step panel and cards included) left out, JPEG,
///   a new shot id and its mapping kept for later `hit_test` / `input`, the pointer in shot pixels and a short AX
///   context (front app, focused element). `zoom` renders a region of the latest shot at the same size bound.
/// - `hit_test`: the facts of the element at a shot point (or the focus), and the mapped screen point.
/// - `input`: `CuChecks`, then `CuInput`, on this service's serial queue.
public final class CuService: @unchecked Sendable {
    public let queue = DispatchQueue(label: "handcuffs.cu", qos: .userInitiated)
    let checks: CuChecks
    let input: CuInput
    let capture: any DisplayCaptureBackend
    let longEdge: Int
    let send: @Sendable (HCMessage) -> Void
    /// file-tools (ADR 0079): the `files` member's effects; nil refuses it (`unsupported`).
    let files: FileTools?
    /// integrations (ADR 0085): the calendar, reminders and contacts stores; nil refuses it (`unsupported`).
    let integrations: IntegrationTools?
    /// ADR 0082: Chromium's fuller accessibility tree while the agent works on it; nil in tests (no flag).
    public var webFlag: CuWebFlag?
    /// Live map (v1.25): `map` and `input` member `map_act`; nil refuses them.
    var map: MapService?
    var world: CuWorld { checks.world }
    var shots: CuShots { checks.shots }

    public init(
        checks: CuChecks, input: CuInput, capture: any DisplayCaptureBackend,
        longEdge: Int = ScreenMap.defaultLongEdge, files: FileTools? = nil,
        integrations: IntegrationTools? = nil, send: @escaping @Sendable (HCMessage) -> Void
    ) {
        self.files = files
        self.integrations = integrations
        self.checks = checks
        self.input = input
        self.capture = capture
        self.longEdge = longEdge
        self.send = send
    }

    public func handle(_ message: HCMessage) {
        switch message.body {
        case .screen(let body):
            Task { await self.reply(message, self.screen(message.id, body, agent: message.agent)) }
        case .hitTest(let body):
            queue.async { self.reply(message, .hitResult(self.hit(message.id, body, agent: message.agent))) }
        case .map:
            if let map {
                map.handle(message)
            } else {
                reply(
                    message, .mapResult(MapResultBody(replyTo: message.id, status: .refused, reason: .failed))
                )
            }
        case .input(let body) where body.member == .mapAct:
            if let map {
                map.handle(message)
            } else {
                reply(
                    message,
                    .inputResult(
                        InputResultBody(
                            actionId: body.actionId, status: .refused, reason: .unsupported, ms: nil)))
            }
        case .input(let body) where body.member == .files:
            queue.async { self.runFiles(message, body) }
        case .input(let body) where body.member == .integration:
            queue.async { self.runIntegration(message, body) }
        case .input(let body):
            queue.async { self.reply(message, .inputResult(self.run(message, body))) }
        default:
            return
        }
    }

    func reply(_ request: HCMessage, _ body: HCBody) {
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        send(HCMessage(id: HCMessage.makeID(), agent: request.agent, tsNs: tsNs, body: body))
    }

    // MARK: - input

    func run(_ message: HCMessage, _ body: InputBody) -> InputResultBody {
        let start = world.nowNs()
        switch checks.run(message, body) {
        case .failure(let reason):
            return InputResultBody(actionId: body.actionId, status: .refused, reason: reason, ms: nil)
        case .success(let passed):
            // ADR 0082: the front window's snapshot right before the post, then whether the step changed it
            let measured = CuChange.measured.contains(body.member)
            var before: CuSnapshot?
            let (outcome, staleWhy) = input.noted(passed) { pid in
                if measured { before = self.world.snapshot(pid) }
            }
            let ms = Int(max(0, world.nowNs() - start) / 1_000_000)
            switch outcome {
            case .success:
                let changed = CuChange.watch(
                    before: before, read: { passed.pid.flatMap { self.world.snapshot($0) } },
                    sleepMs: world.sleepMs, stopped: { self.checks.latch.isStopped })
                return InputResultBody(
                    actionId: body.actionId, status: .done, reason: nil, ms: ms, changed: changed)
            case .failure(let reason):
                let refused: Set<InputReason> = [
                    .stale, .stopped, .notArmed, .replaced, .secureField, .wrongApp,
                ]
                return InputResultBody(
                    actionId: body.actionId, status: refused.contains(reason) ? .refused : .failed,
                    reason: reason, ms: refused.contains(reason) ? nil : ms, staleWhy: staleWhy)
            }
        }
    }

    // MARK: - hit_test

    func hit(_ id: String, _ body: HitTestBody, agent: String = "") -> HitResultBody {
        func refused(_ why: HitRefusal) -> HitResultBody {
            HitResultBody(replyTo: id, status: .refused, reason: why, facts: nil, screen: nil)
        }
        if checks.latch.isStopped { return refused(.stopped) }
        if world.privateMode() { return refused(.privateMode) }
        guard let shot = shots.get(body.shotId) else { return refused(.stale) }
        var app: CuApp?
        var point: InputPoint?
        var screen: Point?
        if let p = body.point {
            guard let mapped = ScreenMap.toScreen(x: p.x, y: p.y, in: shot) else {
                return refused(.outOfRange)
            }
            point = InputPoint(x: mapped.x, y: mapped.y)
            screen = Point(x: Int(mapped.x.rounded()), y: Int(mapped.y.rounded()))
            app = point.flatMap { world.appAt($0) }
        } else {
            app = world.frontApp()
        }
        if let bundle = app?.bundleID, CaptureExclusions.excluded(bundle) { return refused(.deniedApp) }
        if let app, world.isOwn(app.pid, app.bundleID) { return refused(.deniedApp) }
        // vision-p2 (M3): nothing is read in a private browsing window (at the point, or the front one).
        if let app, world.privateWindow(app.pid) { return refused(.privateWindow) }
        if let front = world.frontApp(), front.pid != app?.pid, world.privateWindow(front.pid) {
            return refused(.privateWindow)
        }
        // ADR 0082: the element is read only after those checks, with a Chromium browser's fuller tree on
        if let app { webFlag?.prepare(agent: agent, pid: app.pid) }
        let element: CuElement? = app.flatMap { app in
            if let point { world.element(app.pid, point) } else { world.focused(app.pid) }
        }
        guard let app, let element else {
            return HitResultBody(replyTo: id, status: .none, reason: nil, facts: nil, screen: screen)
        }
        let fingerprint = element.fingerprint(owner: app.bundleID)
        // click-identity (ADR 0082): kept so the input's pre-post check can find this very element again
        shots.judged.add(fingerprint, CuJudged.Entry(pid: app.pid, owner: app.bundleID, element: element))
        let facts = HitFacts(
            role: Self.role(element.role), subrole: Self.role(element.subrole),
            label: Self.cap(element.label),
            near: Self.cap(element.near), value: element.secure ? nil : Self.cap(element.value),
            secure: element.secure, inWeb: element.ancestry?.inWeb ?? element.inWeb,
            container: element.ancestry?.container.flatMap { HitContainer(rawValue: $0.rawValue) },
            inSearch: element.ancestry?.inSearch, inToolbar: element.ancestry?.inToolbar,
            autocomplete: element.ancestry?.autocomplete, defaultButton: element.ancestry?.defaultButton,
            bundleId: app.bundleID, pid: Int(app.pid), fingerprint: fingerprint,
            site: Self.site(element.site))
        return HitResultBody(replyTo: id, status: .ok, reason: nil, facts: facts, screen: screen)
    }

    /// v1.19: a page URL's host only (lowercase letters, digits, dots, hyphens; ≤ 253), or nil.
    static func site(_ url: String?) -> String? {
        guard let summary = CuContext.urlSummary(url) else { return nil }
        let host = String(summary.prefix { $0 != "/" })
        let ok =
            (1...253).contains(host.count)
            && host.allSatisfy { $0.isASCII && ($0.isLowercase || $0.isNumber || $0 == "." || $0 == "-") }
        return ok ? host : nil
    }

    static func role(_ text: String?) -> String? {
        guard let text, (1...64).contains(text.count), text.allSatisfy({ $0.isASCII && $0.isLetter }) else {
            return nil
        }
        return text
    }

    static func cap(_ text: String?, _ max: Int = 80) -> String? {
        guard let text, !text.isEmpty else { return nil }
        return String(text.unicodeScalars.prefix(max).map(Character.init))
    }
}
