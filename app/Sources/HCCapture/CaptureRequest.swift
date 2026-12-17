import Foundation

/// The app an agent has claimed (CLAUDE.md: app claims flow through every path).
public struct CaptureClaim: Sendable, Equatable {
    public var bundleID: String
    /// nil when the target's pid could not be resolved; such a claim is never captured.
    public var pid: Int32?

    public init(bundleID: String, pid: Int32?) {
        self.bundleID = bundleID
        self.pid = pid
    }
}

/// One capture request. `windowID` or `windowFrame` pick a window; without either the claimed app must
/// have exactly one layer-0 window.
public struct CaptureRequest: Sendable, Equatable {
    public var agent: String
    public var claim: CaptureClaim
    public var windowID: UInt32?
    /// The AX root window frame the walk saw (points); matched by identical rounded bounds.
    public var windowFrame: CaptureRect?

    public init(agent: String, claim: CaptureClaim, windowID: UInt32? = nil, windowFrame: CaptureRect? = nil)
    {
        self.agent = agent
        self.claim = claim
        self.windowID = windowID
        self.windowFrame = windowFrame
    }
}

/// Private mode for capture (spec US-12, S-13). Mirrors HCClient's `PrivateLatch.State` (off / app /
/// invalid); HCClient maps the latch onto it when capture is wired (F077), since HCCapture can't import
/// HCClient. Bundle ids compare byte for byte, the same rule as `PrivateLatch.same` and the brain.
public enum CapturePrivacy: Sendable, Equatable {
    case off
    case only(String)
    case refuseAll
}

/// Our own processes: never captured.
public struct OwnProcesses: Sendable, Equatable {
    public var pids: Set<Int32>
    public var bundleIDs: Set<String>

    public init(pids: Set<Int32>, bundleIDs: Set<String>) {
        self.pids = pids
        self.bundleIDs = bundleIDs
    }

    /// This process, and its bundle id when it has one. F077 adds the overlay's pid.
    public static var current: OwnProcesses {
        OwnProcesses(pids: [getpid()], bundleIDs: Set([Bundle.main.bundleIdentifier].compactMap { $0 }))
    }
}

public enum CaptureLimitsError: Error, Equatable, Sendable {
    case maxLongEdge, qualities, maxBytes, budget
}

/// Size, quality and time limits. Every field is validated at init.
public struct CaptureLimits: Sendable, Equatable {
    public let maxLongEdge: Int
    /// JPEG qualities tried in order; strictly decreasing, each in (0, 1).
    public let qualities: [Double]
    public let maxBytes: Int
    /// Checked after listing and after capture. Encoding runs after the last check and is bounded by the
    /// ladder length instead.
    public let budget: Duration

    public static let standard = CaptureLimits(unchecked: ())

    public init(
        maxLongEdge: Int = 1280, qualities: [Double] = [0.6, 0.45, 0.3, 0.2], maxBytes: Int = 409_600,
        budget: Duration = .milliseconds(250)
    ) throws(CaptureLimitsError) {
        guard (1...1280).contains(maxLongEdge) else { throw .maxLongEdge }
        guard !qualities.isEmpty, qualities.allSatisfy({ $0 > 0 && $0 < 1 }),
            zip(qualities, qualities.dropFirst()).allSatisfy({ $0 > $1 })
        else { throw .qualities }
        guard maxBytes >= 1 else { throw .maxBytes }
        guard budget > .zero else { throw .budget }
        self.maxLongEdge = maxLongEdge
        self.qualities = qualities
        self.maxBytes = maxBytes
        self.budget = budget
    }

    private init(unchecked: Void) {
        maxLongEdge = 1280
        qualities = [0.6, 0.45, 0.3, 0.2]
        maxBytes = 409_600
        budget = .milliseconds(250)
    }
}
