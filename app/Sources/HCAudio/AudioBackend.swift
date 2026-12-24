import Foundation
import HCProtocol

/// The microphone permission, read as a status only (never a prompt).
public enum MicPermission: String, Sendable, Equatable {
    case granted, denied
    case notDetermined = "not_determined"

    /// The `hello.permissions.microphone` value.
    public var wire: PermissionState {
        switch self {
        case .granted: .granted
        case .denied: .denied
        case .notDetermined: .notDetermined
        }
    }
}

/// The PCM layout the analyzer asked for; the microphone is converted to it.
public struct AudioFormatSpec: Sendable, Equatable {
    public enum Sample: Sendable, Equatable {
        case int16, float32
    }

    public var sampleRate: Int
    public var channels: Int
    public var sample: Sample

    public init(sampleRate: Int, channels: Int, sample: Sample) {
        self.sampleRate = sampleRate
        self.channels = channels
        self.sample = sample
    }
}

/// The samples of one chunk, opaque to pure code (the real one wraps a converted PCM buffer).
public protocol AudioPayload: Sendable {}

/// Contiguous audio: `startFrame` counts frames at `sampleRate` from the start of this capture.
public struct AudioChunk: Sendable {
    public var startFrame: Int64
    public var frameCount: Int
    public var sampleRate: Int
    public var payload: any AudioPayload
    /// The chunk's RMS level in whole dBFS (`AudioLevel`), nil if unknown (F094). Transient: it is never
    /// stored, sent or logged.
    public var level: Int?

    public init(
        startFrame: Int64, frameCount: Int, sampleRate: Int, payload: any AudioPayload, level: Int? = nil
    ) {
        self.startFrame = startFrame
        self.frameCount = frameCount
        self.sampleRate = sampleRate
        self.payload = payload
        self.level = level
    }
}

/// Codes only, never a message string (S-14).
public enum AudioBackendError: Error, Equatable, Sendable {
    case permissionDenied
    case noInputDevice
    case configurationChanged
    case failed(code: Int)

    /// A stable number for statuses and spans.
    public var code: Int {
        switch self {
        case .permissionDenied: 1
        case .noInputDevice: 2
        case .configurationChanged: 3
        case .failed(let code): code
        }
    }
}

/// The microphone seam (plan § 2.2). The real backend is AVAudioEngine; tests use a fake.
public protocol AudioBackend: Sendable {
    /// The recording permission as it stands. Never prompts.
    func microphonePermission() -> MicPermission
    /// Starts capture converted to `format`; chunks arrive on any thread. The real backend re-checks the
    /// permission first and throws `.permissionDenied` before touching the input device.
    func start(
        format: AudioFormatSpec, onChunk: @escaping @Sendable (AudioChunk) -> Void,
        onInterrupt: @escaping @Sendable (AudioBackendError) -> Void
    ) throws(AudioBackendError)
    /// Idempotent. The controller also drops any chunk that arrives after it.
    func stop()
    /// ADR 0083: the running capture's echo mode (voice processing on, or the raw microphone); nil while stopped.
    var echoMode: EchoMode? { get }
    /// ADR 0083: told, on any thread, when a running capture's echo mode changes (voice processing gave only
    /// silence and the raw microphone took over). The latest observer replaces any earlier one.
    func observeEcho(_ onChange: @escaping @Sendable (EchoMode) -> Void)
}

extension AudioBackend {
    /// A backend that knows nothing of echo cancellation is the raw microphone.
    public var echoMode: EchoMode? { nil }
    public func observeEcho(_ onChange: @escaping @Sendable (EchoMode) -> Void) {}
}
