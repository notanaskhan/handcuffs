import Foundation

/// ADR 0088 (protocol v1.23): client → brain audio for cloud speech, sent only for a `listen{start}` that said
/// `stream: true`, after on-device voice detection heard speech. Audio and keyterms are the user's own data:
/// descriptions and mirrors show sizes only.
public struct AudioBeginBody: Codable, Sendable, Equatable {
    public static let maxKeyterms = 50
    public static let maxKeytermLength = 40
    public var utteranceId: String
    public var keyterms: [String]

    public init(utteranceId: String, keyterms: [String]) {
        self.utteranceId = utteranceId
        self.keyterms = keyterms
    }
}

public struct AudioFrameBody: Codable, Sendable, Equatable {
    /// 80 ms of 16 kHz mono PCM16.
    public static let maxBytes = 2560
    public static let maxSeq = 100_000
    public var utteranceId: String
    public var seq: Int
    /// Base64 of the frame's little-endian PCM16 samples.
    public var pcm: String

    public init(utteranceId: String, seq: Int, pcm: String) {
        self.utteranceId = utteranceId
        self.seq = seq
        self.pcm = pcm
    }

    public init(utteranceId: String, seq: Int, bytes: Data) {
        self.init(utteranceId: utteranceId, seq: seq, pcm: bytes.base64EncodedString())
    }
}

public struct AudioEndBody: Codable, Sendable, Equatable {
    public var utteranceId: String
    /// Frames the client's bounded queue dropped (oldest first) for this utterance.
    public var dropped: Int

    public init(utteranceId: String, dropped: Int) {
        self.utteranceId = utteranceId
        self.dropped = dropped
    }
}

extension AudioBeginBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self, children: ["utteranceId": utteranceId, "keyterms": keyterms.count], displayStyle: .struct)
    }
}

extension AudioFrameBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self, children: ["utteranceId": utteranceId, "seq": seq, "pcm": "\(pcm.utf8.count) chars"],
            displayStyle: .struct)
    }
}

extension AudioEndBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(self, children: ["utteranceId": utteranceId, "dropped": dropped], displayStyle: .struct)
    }
}
