import AVFAudio
import Dispatch
import HCAppCore

/// F102 (contract § 0.6; ADR 0043): the app's one microphone permission read and its one request, the only app
/// file that imports AVFAudio (guardrail G-V3). The app never captures audio; the client does, and only reads the
/// permission (F093). `request` is called only from a push-to-talk press (PTTModel), never at launch.
/// AVAudioApplication `recordPermission` (macOS 14.0+, AVAudioApplication.h:109) and
/// `requestRecordPermission(completionHandler:)` (macOS 14.0+, :119), not deprecated in the 27.3 SDK.
/// https://developer.apple.com/documentation/avfaudio/avaudioapplication/requestrecordpermission(completionhandler:)
/// The prompt shows Info.plist's NSMicrophoneUsageDescription.
final class SystemMicAccess: MicAccess {
    func status() -> MicStatus {
        switch AVAudioApplication.shared.recordPermission {
        case .granted: .granted
        case .denied: .denied
        default: .undetermined
        }
    }

    func request(_ done: @escaping (Bool) -> Void) {
        let reply = Reply(done)
        AVAudioApplication.requestRecordPermission { granted in
            DispatchQueue.main.async { reply.call(granted) }
        }
    }

    /// The completion, carried to the main queue (it is only ever called there).
    private final class Reply: @unchecked Sendable {
        let done: (Bool) -> Void
        init(_ done: @escaping (Bool) -> Void) { self.done = done }
        func call(_ granted: Bool) { done(granted) }
    }
}
