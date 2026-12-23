import CoreGraphics
import Foundation
import HCCapture
import HCProtocol

/// file-tools (ADR 0079, protocol v1.18): the `files` member on the service's serial queue. `CuChecks` first
/// (stopped, Live, ticket, arm id, task fence, expiry, replay, Private mode, a private window in front, the
/// user's hands), then `FileTools`, which re-resolves and re-confines every path and re-reads the latch before
/// each effect. A screenshot captures through the service's own capture backend with the capture exclusions,
/// and is refused when the front app is never captured or a private browsing window is in front.
extension CuService {
    static let finder = "com.apple.finder"
    /// A screenshot file is the Retina (2x) picture, its long edge at most this many pixels.
    static let shotLongEdge = 6144
    static let refusedReasons: Set<InputReason> = [
        .stale, .stopped, .notArmed, .replaced, .wrongApp, .offLimits, .notFound, .exists, .privateWindow,
        .unsupported,
    ]

    func runFiles(_ message: HCMessage, _ body: InputBody) {
        let start = world.nowNs()
        let passed: CuChecks.Passed
        switch checks.run(message, body) {
        case .failure(let why):
            return reply(
                message, .inputResult(.init(actionId: body.actionId, status: .refused, reason: why, ms: nil)))
        case .success(let got): passed = got
        }
        guard let tools = files, let args = body.args.files, body.app.bundleId == Self.finder else {
            return reply(message, .inputResult(Self.result(body, .failure(.unsupported), ms: nil)))
        }
        let checks = self.checks
        let agent = passed.agent
        let seq = body.taskSeq
        if args.op != .screenshot {
            let got = tools.run(args) { checks.held(agent: agent, seq: seq) }
            return reply(message, .inputResult(Self.result(body, got, ms: elapsed(start))))
        }
        Task {
            let got = await tools.screenshot(args, held: { checks.held(agent: agent, seq: seq) }) {
                await self.fileImage($0)
            }
            self.queue.async {
                self.reply(message, .inputResult(Self.result(body, got, ms: self.elapsed(start))))
            }
        }
    }

    func elapsed(_ start: Int64) -> Int { Int(min(600_000, max(0, world.nowNs() - start) / 1_000_000)) }

    static func result(_ body: InputBody, _ got: FileTools.Outcome, ms: Int?) -> InputResultBody {
        switch got {
        case .success(let outcome):
            return InputResultBody(
                actionId: body.actionId, status: .done, reason: nil, ms: ms, files: outcome)
        case .failure(let why):
            let refused = refusedReasons.contains(why)
            return InputResultBody(
                actionId: body.actionId, status: refused ? .refused : .failed, reason: why,
                ms: refused ? nil : ms)
        }
    }

    /// The front window (or the whole main display) at its backing resolution, with every excluded app's
    /// windows left out; nil when stopped, without Screen Recording, or when the front app is never captured.
    func fileImage(_ window: FileWindow) async -> CGImage? {
        if checks.latch.isStopped || world.privateMode() || !capture.screenRecordingGranted() { return nil }
        let front = world.frontApp()
        if let bundle = front?.bundleID, CaptureExclusions.excluded(bundle) { return nil }
        if let front, world.isOwn(front.pid, front.bundleID) || world.privateWindow(front.pid) { return nil }
        // security pass M5: no picture while any visible window is a private browsing window
        if world.visibleApps().contains(where: { world.privateWindow($0) }) { return nil }
        guard let display = try? await capture.mainDisplay() else { return nil }
        var source: CaptureRect?
        if window == .front {
            guard let front, let frame = world.frontWindowFrame(front.pid) else { return nil }
            let local = CaptureRect(
                x: frame.x - display.frame.x, y: frame.y - display.frame.y, w: frame.w, h: frame.h)
            guard local.w >= 1, local.h >= 1, local.x >= 0, local.y >= 0,
                local.x + local.w <= display.frame.w + 0.5, local.y + local.h <= display.frame.h + 0.5
            else { return nil }  // a window across displays or off screen: not captured
            source = local
        }
        let points = source ?? CaptureRect(x: 0, y: 0, w: display.frame.w, h: display.frame.h)
        guard
            let size = CaptureSizing.fit(
                pointWidth: points.w, pointHeight: points.h, scale: 2, maxLongEdge: Self.shotLongEdge)
        else { return nil }
        let image = try? await capture.captureDisplay(
            display.displayID, size: size, source: source, excluded: { CaptureExclusions.excluded($0) })
        return checks.latch.isStopped ? nil : image
    }
}
