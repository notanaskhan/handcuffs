import CoreGraphics
import Foundation

/// Runs one capture: policy → preflight → list → select → scale → fit → capture → encode, timing every
/// stage on the injected clock. Never logs (spec S-14).
///
/// The budget is checked after listing (a spent budget skips the capture) and after the capture (the
/// frame is discarded). Encoding runs after the last check: its time counts in `totalUs` but can't
/// cause `timed_out`; it is bounded by the encoder's ladder instead.
public struct CaptureService<Backend: CaptureBackend, Timer: Clock<Duration>>: Sendable {
    public typealias Encode = @Sendable (CGImage, CaptureLimits) throws -> EncodedJPEG

    private let backend: Backend
    private let clock: Timer
    private let privacy: CapturePrivacy
    private let own: OwnProcesses
    private let limits: CaptureLimits
    private let encode: Encode

    public init(
        backend: Backend, clock: Timer, privacy: CapturePrivacy, own: OwnProcesses = .current,
        limits: CaptureLimits = .standard,
        encode: @escaping Encode = { image, limits in try FrameEncoder.encode(image, limits: limits) }
    ) {
        self.backend = backend
        self.clock = clock
        self.privacy = privacy
        self.own = own
        self.limits = limits
        self.encode = encode
    }

    public func capture(_ request: CaptureRequest) async -> CaptureOutcome {
        let start = clock.now
        var span = CaptureSpan(agent: request.agent)
        func refuse(_ reason: CaptureRefusal) -> CaptureOutcome {
            span.totalUs = micros(start.duration(to: clock.now))
            return .refused(reason, span)
        }
        if let reason = CapturePolicy.admit(request, privacy: privacy, own: own) { return refuse(reason) }
        span.stage = .preflight
        guard backend.screenRecordingGranted() else { return refuse(.noPermission) }

        span.stage = .list
        let listed = clock.now
        let windows: [CaptureWindow]
        do {
            windows = try await backend.windows()
        } catch {
            span.listUs = micros(listed.duration(to: clock.now))
            return refuse(Self.reason(error))
        }
        span.listUs = micros(listed.duration(to: clock.now))

        span.stage = .select
        let window: CaptureWindow
        switch CapturePolicy.select(request, windows: windows, privacy: privacy, own: own) {
        case .success(let picked): window = picked
        case .failure(let reason): return refuse(reason)
        }
        span.stage = .scale
        let scale: Double
        do {
            scale = try backend.pointPixelScale(windowID: window.windowID)
        } catch {
            return refuse(Self.reason(error))
        }
        guard
            let size = CaptureSizing.fit(
                pointWidth: window.frame.w, pointHeight: window.frame.h, scale: scale,
                maxLongEdge: limits.maxLongEdge)
        else { return refuse(.emptyWindow) }
        guard start.duration(to: clock.now) <= limits.budget else { return refuse(.timedOut) }

        span.stage = .capture
        let captureStart = clock.now
        let image: CGImage
        do {
            image = try await backend.capture(
                windowID: window.windowID, pixelWidth: size.width, pixelHeight: size.height)
        } catch {
            span.captureUs = micros(captureStart.duration(to: clock.now))
            return refuse(Self.reason(error))
        }
        span.captureUs = micros(captureStart.duration(to: clock.now))
        guard start.duration(to: clock.now) <= limits.budget else { return refuse(.timedOut) }

        span.stage = .encode
        let encodeStart = clock.now
        let jpeg: EncodedJPEG
        do {
            jpeg = try encode(image, limits)
        } catch {
            span.encodeUs = micros(encodeStart.duration(to: clock.now))
            return refuse(error as? EncodeError == .tooLarge ? .tooLarge : .captureFailed)
        }
        span.encodeUs = micros(encodeStart.duration(to: clock.now))
        span.stage = .done
        span.totalUs = micros(start.duration(to: clock.now))
        return .captured(
            CapturedFrame(
                jpeg: jpeg.data, pixelWidth: jpeg.pixelWidth, pixelHeight: jpeg.pixelHeight,
                quality: jpeg.quality,
                windowID: window.windowID, ownerPID: window.ownerPID ?? 0, agent: request.agent,
                claimBundleID: request.claim.bundleID, span: span))
    }

    private static func reason(_ error: CaptureBackendError) -> CaptureRefusal {
        error == .permissionDenied ? .noPermission : .captureFailed
    }

    private func micros(_ duration: Duration) -> Int64 {
        let (seconds, attoseconds) = duration.components
        return seconds * 1_000_000 + attoseconds / 1_000_000_000_000
    }
}
