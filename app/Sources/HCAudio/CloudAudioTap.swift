import Foundation

/// ADR 0088: one utterance's audio for cloud speech, as the controller sees it. Nothing here opens a network
/// connection: events go to the client's sender, which writes them to the brain socket like every other message.
public enum CloudAudioEvent: Sendable, Equatable {
    case begin(utteranceId: String)
    /// Little-endian PCM16, 16 kHz mono, at most `CloudAudioTap.frameSamples` samples.
    case frame(utteranceId: String, seq: Int, pcm: Data)
    case end(utteranceId: String)
    /// Security pass H1: the utterance ended without a commit (cancel, stop, failure): drop what is queued.
    case abort(utteranceId: String)
}

/// A payload that can give its audio as 16 kHz mono PCM16 (the real mic buffer; test payloads).
public protocol PCM16Convertible: AudioPayload {
    func pcm16Mono(sampleRate target: Int) -> [Int16]
}

/// ADR 0088: the controller's per-utterance cloud audio, called under the controller lock (cheap: append and
/// slice only). Audio is held until on-device voice detection hears speech (`speech: true`); then the last
/// 300 ms (pre-roll) and everything after go out in 80 ms frames. `finish` sends what is left and the end.
/// Nothing is sent for an utterance in which no speech was heard. Never stored, never logged.
public struct CloudAudioTap: Sendable {
    public static let sampleRate = 16_000
    public static let frameSamples = 1_280  // 80 ms
    public static let prerollSamples = 4_800  // 300 ms
    public static let maxSeq = 100_000

    public let utteranceId: String
    let emit: @Sendable (CloudAudioEvent) -> Void
    public private(set) var started = false
    public private(set) var finished = false
    private var preroll: [Int16] = []
    private var pending: [Int16] = []
    private var seq = 0

    public init(utteranceId: String, emit: @escaping @Sendable (CloudAudioEvent) -> Void) {
        self.utteranceId = utteranceId
        self.emit = emit
    }

    public mutating func push(_ samples: [Int16], speech: Bool) {
        guard !finished else { return }
        if !started {
            guard speech else {
                preroll += samples
                if preroll.count > Self.prerollSamples {
                    preroll.removeFirst(preroll.count - Self.prerollSamples)
                }
                return
            }
            started = true
            emit(.begin(utteranceId: utteranceId))
            pending = preroll + samples  // 300 ms before the speech, then the speech
            preroll = []
        } else {
            pending += samples
        }
        while pending.count >= Self.frameSamples {
            send(Array(pending.prefix(Self.frameSamples)))
            pending.removeFirst(Self.frameSamples)
        }
    }

    public mutating func finish() {
        guard !finished else { return }
        finished = true
        preroll = []
        guard started else { return }
        if !pending.isEmpty { send(pending) }
        pending = []
        emit(.end(utteranceId: utteranceId))
    }

    /// Security pass H1: no commit (Esc, a stop, a failure): nothing more is sent; queued audio is dropped.
    public mutating func abandon() {
        guard !finished else { return }
        finished = true
        preroll = []
        pending = []
        if started { emit(.abort(utteranceId: utteranceId)) }
    }

    private mutating func send(_ samples: [Int16]) {
        guard seq <= Self.maxSeq else { return }
        emit(.frame(utteranceId: utteranceId, seq: seq, pcm: Self.bytes(samples)))
        seq += 1
    }

    static func bytes(_ samples: [Int16]) -> Data {
        var data = Data(capacity: samples.count * 2)
        for sample in samples {
            let value = UInt16(bitPattern: sample.littleEndian)
            data.append(UInt8(value & 0xFF))
            data.append(UInt8(value >> 8))
        }
        return data
    }

    /// Float samples in -1...1 at `rate` to 16 kHz PCM16 (nearest-sample decimation or repetition; speech
    /// recognition tolerates it, and the real mic usually runs at 16 kHz for the analyzer already).
    public static func resample(_ samples: [Float], from rate: Int, to target: Int = sampleRate) -> [Int16] {
        guard rate > 0, target > 0, !samples.isEmpty else { return [] }
        let count = Int((Int64(samples.count) * Int64(target)) / Int64(rate))
        var out = [Int16]()
        out.reserveCapacity(count)
        for index in 0..<count {
            let source = min(samples.count - 1, Int((Int64(index) * Int64(rate)) / Int64(target)))
            let clamped = max(-1, min(1, samples[source]))
            out.append(Int16(clamped * Float(Int16.max)))
        }
        return out
    }
}
