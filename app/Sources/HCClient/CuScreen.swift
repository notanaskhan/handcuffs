import CoreGraphics
import Foundation
import HCCapture
import HCInput
import HCProtocol

/// vision-core: the `screen` answer (CuService). Frames live in memory only; nothing is written to disk.
extension CuService {
    static let maxJPEGBytes = 250 * 1024

    func screen(_ id: String, _ body: ScreenBody, agent: String = "") async -> HCBody {
        func refused(_ why: ScreenRefusal) -> HCBody { .screenResult(.refused(replyTo: id, why)) }
        if checks.latch.isStopped { return refused(.stopped) }
        if world.privateMode() { return refused(.privateMode) }
        guard capture.screenRecordingGranted() else { return refused(.noPermission) }
        let front = world.frontApp()
        if let bundle = front?.bundleID, CaptureExclusions.excluded(bundle) { return refused(.deniedApp) }
        // vision-p2 (M3, docs/policy.md): a private browsing window in front is never captured.
        if let front, world.privateWindow(front.pid) { return refused(.privateWindow) }
        // ADR 0082: a Chromium browser's fuller tree on before the turn's context read (the first wait ≤ 3 s)
        if body.purpose == .turn, let front { webFlag?.prepare(agent: agent, pid: front.pid) }
        if body.purpose == .cursor {
            guard let shot = shots.latest else { return refused(.failed) }
            return .screenResult(
                ScreenResultBody(
                    replyTo: id, status: .ok, reason: nil, shotId: shot.0, width: shot.1.width,
                    height: shot.1.height, image: nil, cursor: cursor(in: shot.1), context: nil))
        }
        let display: DisplayFacts?
        do {
            display = try await capture.mainDisplay()
        } catch {
            return refused(error == .permissionDenied ? .noPermission : .failed)
        }
        guard let display,
            let full = ScreenMap.shot(
                displayID: display.displayID, frame: display.frame,
                longEdge: longEdge)
        else { return refused(.failed) }
        var size = PixelSize(width: full.width, height: full.height)
        var source: CaptureRect?
        if body.purpose == .zoom {
            guard let region = body.region, let latest = shots.latest,
                let rect = ScreenMap.sourceRect(
                    x0: region.x0, y0: region.y0, x1: region.x1, y1: region.y1, in: latest.1),
                let fitted = ScreenMap.fit(pointWidth: rect.w, pointHeight: rect.h, longEdge: longEdge)
            else { return refused(.failed) }
            source = rect
            // a zoom renders the region at the display's backing scale, still bounded by the long edge
            size =
                ScreenMap.fit(pointWidth: rect.w * 2, pointHeight: rect.h * 2, longEdge: longEdge) ?? fitted
        }
        let image: CGImage
        do {
            image = try await capture.captureDisplay(
                display.displayID, size: size, source: source, excluded: { CaptureExclusions.excluded($0) })
        } catch {
            return refused(error == .permissionDenied ? .noPermission : .failed)
        }
        if checks.latch.isStopped { return refused(.stopped) }
        guard let limits = try? CaptureLimits(maxLongEdge: longEdge, maxBytes: Self.maxJPEGBytes),
            let jpeg = try? FrameEncoder.encode(image, limits: limits)
        else { return refused(.failed) }
        let shotID = CuShots.newID()
        if body.purpose == .turn { shots.add(shotID, full) }
        let context = front.map { app in
            let focus = world.focused(app.pid)
            // vision-p2: the window title, a browser's URL and the labelled controls (turn shots only)
            let window = body.purpose == .turn ? world.windowContext(app) : nil
            return ScreenContext(
                app: Self.cap(app.name, 128), bundleId: app.bundleID, pid: Int(app.pid),
                windowTitle: Self.cap(window?.title, CuContext.titleMax),
                url: CuContext.isBrowser(app.bundleID) ? CuContext.urlSummary(window?.url) : nil,
                focused: focus.map {
                    ScreenFocused(role: Self.role($0.role), label: Self.cap($0.label), secure: $0.secure)
                }, controls: window.map { CuContext.controls($0.controls, shot: full) } ?? [])
        }
        return .screenResult(
            ScreenResultBody(
                replyTo: id, status: .ok, reason: nil, shotId: shotID,
                width: body.purpose == .turn ? full.width : jpeg.pixelWidth,
                height: body.purpose == .turn ? full.height : jpeg.pixelHeight,
                image: ScreenImage(mediaType: "image/jpeg", data: jpeg.data.base64EncodedString()),
                cursor: body.purpose == .turn ? cursor(in: full) : nil, context: context,
                display: body.purpose == .turn ? Self.points(display.frame) : nil))
    }

    /// v1.29: the display's size in points (1...100000), nil when unusable.
    static func points(_ frame: CaptureRect) -> ScreenDisplay? {
        guard frame.w.isFinite, frame.h.isFinite, frame.w >= 1, frame.h >= 1, frame.w <= 100_000,
            frame.h <= 100_000
        else { return nil }
        return ScreenDisplay(w: Int(frame.w.rounded()), h: Int(frame.h.rounded()))
    }

    private func cursor(in shot: ShotFrame) -> ShotPoint? {
        guard let point = world.pointer(), let mapped = ScreenMap.toShot(x: point.x, y: point.y, in: shot)
        else {
            return nil
        }
        return ShotPoint(x: mapped.x, y: mapped.y)
    }
}
