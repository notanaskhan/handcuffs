import Foundation

/// ADR 0083: how the microphone hears the Mac's own sound. `cancelled`: Apple's voice processing is on, so what
/// the output device plays (Housefly's spoken answer, a video, music) is taken out of the input. `raw`: the plain
/// microphone (voice processing failed to start, or gave only digital silence on this device), so the app keeps
/// its speaking guard. Never text; a closed value on the wire (`listen_status.echo`).
public enum EchoMode: String, Sendable, Equatable {
    case cancelled, raw
}

/// ADR 0083: voice processing that delivers nothing but exact zeros (seen with some Bluetooth and multi-channel
/// devices) is given up for the raw microphone after `silenceSeconds` of input. The first buffer with any
/// non-zero sample settles it: voice processing works, and the watch says nothing more. Pure; the real backend
/// feeds it from the tap.
public struct EchoWatch: Sendable, Equatable {
    public static let silenceSeconds = 2.0
    public let limitFrames: Int
    public private(set) var silentFrames = 0
    public private(set) var settled = false

    public init(sampleRate: Double) {
        limitFrames = max(1, Int((sampleRate * Self.silenceSeconds).rounded(.up)))
    }

    /// One buffer: `frames` long, `allZero` when every sample was exactly 0. True exactly once: fall back now.
    public mutating func add(frames: Int, allZero: Bool) -> Bool {
        guard !settled else { return false }
        guard allZero else {
            settled = true
            return false
        }
        silentFrames += max(0, frames)
        guard silentFrames >= limitFrames else { return false }
        settled = true
        return true
    }
}

/// ADR 0083: which input devices voice processing is tried on. A device it failed on (start threw, or the
/// watch fell back) gets the raw microphone until the device list changes (`deviceChanged`), so each
/// hands-free utterance doesn't lose its first 2 s again. Pure.
public struct EchoPlan: Sendable, Equatable {
    public private(set) var failed: Set<UInt32> = []

    public init() {}

    /// nil: the device is unknown; voice processing is still tried (the watch catches silence).
    public func tries(_ device: UInt32?) -> Bool {
        guard let device else { return true }
        return !failed.contains(device)
    }

    public mutating func failed(on device: UInt32?) {
        if let device { failed.insert(device) }
    }

    /// The system's devices changed (an AirPods connect, a new default): everything gets a new try.
    public mutating func deviceChanged() { failed.removeAll() }
}
