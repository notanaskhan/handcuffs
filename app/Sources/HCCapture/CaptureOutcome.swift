import Foundation

/// Why a capture was refused. Raw values are stable wire-ready strings (F076/F077 may send them).
public enum CaptureRefusal: String, Error, Sendable, CaseIterable {
    case privateMode = "private_mode"
    case ownWindow = "own_window"
    case unknownTarget = "unknown_target"
    case noPermission = "no_permission"
    case notFound = "not_found"
    case notClaimedApp = "not_claimed_app"
    case ambiguousWindow = "ambiguous_window"
    case offScreen = "off_screen"
    case emptyWindow = "empty_window"
    case timedOut = "timed_out"
    case captureFailed = "capture_failed"
    case tooLarge = "too_large"
}

/// The last stage a capture reached.
public enum CaptureStage: String, Sendable {
    case policy, preflight, list, select, scale, capture, encode, done
}

/// The capture's timing span: numbers and ids only, never content.
public struct CaptureSpan: Sendable, Equatable {
    public let name = "capture"
    public var agent: String
    public var listUs: Int64 = 0
    public var captureUs: Int64 = 0
    public var encodeUs: Int64 = 0
    public var totalUs: Int64 = 0
    public var stage: CaptureStage = .policy

    public init(agent: String) {
        self.agent = agent
    }
}

/// One captured, downscaled, JPEG-encoded window.
public struct CapturedFrame: Sendable, Equatable {
    public var jpeg: Data
    public var pixelWidth: Int
    public var pixelHeight: Int
    public var quality: Double
    public var windowID: UInt32
    public var ownerPID: Int32
    public var agent: String
    public var claimBundleID: String
    public var span: CaptureSpan
}

public enum CaptureOutcome: Sendable, Equatable {
    case captured(CapturedFrame)
    case refused(CaptureRefusal, CaptureSpan)
}
