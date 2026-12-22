import Foundation

// F052 bring-forward (ADR 0001, ADR 0024): the engine's request, limits, outcomes and timing span.

/// One bring-forward, as the client's handler hands it over. The agent id and the app claim (bundle id and
/// optional pid) flow through to the span and the reply.
public struct BringForwardRequest: Sendable, Equatable {
    public var agent: String
    public var actionID: String
    public var bundleID: String
    public var pid: Int32?
    /// The brain's wait (schema 1…2000 ms); the engine caps it at `BringForwardLimits.maxWait`.
    public var waitMs: Int
    /// F053: on `ok`, keep the target in front and hand back a `HoldRecord` (no restore). False is the F052
    /// combined path (bring, restore, settle), used by `hc-bring-check`.
    public var hold: Bool

    public init(
        agent: String, actionID: String, bundleID: String, pid: Int32?, waitMs: Int, hold: Bool = false
    ) {
        self.agent = agent
        self.actionID = actionID
        self.bundleID = bundleID
        self.pid = pid
        self.waitMs = waitMs
        self.hold = hold
    }
}

public struct BringForwardLimits: Sendable, Equatable {
    public var maxWait: Duration = .milliseconds(300)
    public var pollInterval: Duration = .milliseconds(5)
    /// The AX messaging timeout for each reach poll, in seconds (never more than the time left).
    public var pollAXTimeout: Double = 0.050
    public var returnBudget: Duration = .milliseconds(200)
    public var settle: Duration = .milliseconds(100)
    /// Rev 7: with Stage Manager on or unknown and the target already frontmost (it is arriving on stage),
    /// the wait may run to this instead of `maxWait`, never past the brain's `wait_ms`.
    public var stageMaxWait: Duration = .milliseconds(800)
    /// reach-any (ADR 0069): the wait when the target was on another Space, in full screen, minimized, hidden or
    /// had no window (a Space switch, an un-minimize or a new window), never past the brain's `wait_ms`.
    public var repairMaxWait: Duration = .milliseconds(2000)
    /// reach-any: the in-place wait's poll interval (each poll reads AX and the window list).
    public var repairPoll: Duration = .milliseconds(25)

    public init() {}

    public static func valid(_ limits: BringForwardLimits) -> Bool {
        limits.maxWait > .zero && limits.maxWait <= .milliseconds(300) && limits.pollInterval > .zero
            && limits.pollInterval <= .milliseconds(50) && limits.pollAXTimeout > 0
            && limits.pollAXTimeout <= 0.150
            && limits.returnBudget > .zero && limits.returnBudget <= .milliseconds(500)
            && limits.settle >= .zero
            && limits.settle <= .milliseconds(200) && limits.stageMaxWait >= limits.maxWait
            && limits.stageMaxWait <= .milliseconds(1000) && limits.repairMaxWait >= limits.stageMaxWait
            && limits.repairMaxWait <= .milliseconds(2000) && limits.repairPoll >= limits.pollInterval
            && limits.repairPoll <= .milliseconds(100)
    }
}

/// Why a bring-forward didn't run (or stopped). Every case before the activate call activates nothing.
public enum BringForwardRefusal: Error, Sendable, Equatable {
    case stopped
    case notTrusted
    case notRunning
    /// Reach is `off_space`, `fullscreen` or `minimized` and the engine has no window backend (ADR 0001 § 5;
    /// reach-any brings them forward when it has one).
    case unreachable(ReachCode)
    case hidden
    case notActivatable
    case ownApp
    /// Home unknown, gone or not a `.regular` app: we never activate when we couldn't put the user back.
    case noHome
    case targetIsFrontmost
    /// A live `.regular` third app came to the front while we waited: the user moved on.
    case userSwitched
}

public enum BringForwardFailure: String, Sendable, Equatable {
    case activationDenied = "activation_denied"
    case targetQuit = "target_quit"
    case homeNotRestored = "home_not_restored"
}

public enum BringForwardOutcome: Sendable, Equatable {
    case ok
    /// Reach was already `ok`: nothing activated.
    case alreadyReachable
    /// The wait ran out (see `BringForwardSpan.targetFrontUs` for whether the target ever came forward).
    case timedOut
    case refused(BringForwardRefusal)
    case failed(BringForwardFailure)
}

/// What the restore step found or did.
public enum RestoreResult: String, Sendable, Equatable {
    /// Home was already frontmost.
    case notNeeded = "not_needed"
    case restored
    /// A third app was frontmost: the user's choice is left alone.
    case userMovedOn = "user_moved_on"
    /// Home quit (or its pid now belongs to another process).
    case homeGone = "home_gone"
    /// The frontmost app is unknown or not a regular app (twice) and the target was never seen in front:
    /// home is not forced over it (security review LOW).
    case leftAlone = "left_alone"
    /// Home didn't come back within the return budget.
    case failed
}

public enum BringForwardStage: String, Sendable, Equatable {
    case checks, activate, wait, restore, settle, done
}

/// The `bring_forward` timing span (plan § 4.4). Every outcome carries one. Times from the injected clock.
public struct BringForwardSpan: Sendable, Equatable {
    public let name = "bring_forward"
    public var agent: String
    public var actionID: String
    public var targetBundleID: String
    public var homeBundleID: String?
    /// True iff an activate call for the target was made.
    public var focusChange = false
    public var rung: ActivationRung?
    public var restore: RestoreResult?
    public var stage: BringForwardStage = .checks
    /// Start → the activate call (steps 1–4).
    public var checkUs: Int64 = 0
    /// The activate call itself.
    public var activateUs: Int64?
    /// Activate call → first time the target was frontmost.
    public var targetFrontUs: Int64?
    /// Activate call → reachable.
    public var reachUs: Int64?
    /// Restore start → home frontmost (0 when nothing had to be done).
    public var returnUs: Int64?
    /// Start → end of the restore step; settle is not included.
    public var totalUs: Int64 = 0
    /// The settle watch after the restore (0 when nothing was activated).
    public var settleUs: Int64 = 0
    /// Rev 7: the wait was extended to `stageMaxWait` (Stage Manager on or unknown, target in front).
    public var stageExtended = false
    /// fix-f053-activation D5: what the frontmost sources answered (counts only).
    public var reads = FrontReads()
    /// reach-any (ADR 0069): the window steps that were sent, in order (closed names only).
    public var repairs: [WindowRepairStep] = []
    /// reach-any: the target was already the frontmost app; nothing was activated and no home was recorded.
    public var inPlace = false

    public init(agent: String, actionID: String, targetBundleID: String) {
        self.agent = agent
        self.actionID = actionID
        self.targetBundleID = targetBundleID
    }
}

public struct BringForwardReport: Sendable, Equatable {
    public var outcome: BringForwardOutcome
    public var span: BringForwardSpan
    /// F053: set only for a `hold` request that ended `ok`; the target is still in front.
    public var hold: HoldRecord?

    public init(outcome: BringForwardOutcome, span: BringForwardSpan, hold: HoldRecord? = nil) {
        self.outcome = outcome
        self.span = span
        self.hold = hold
    }
}

/// One poll of the wait, for the manual tool's `--trace` (Rev 7). Pids are not included.
public struct BringForwardPoll: Sendable, Equatable {
    /// Activate call → this poll.
    public var elapsedUs: Int64
    /// The wait's deadline at this poll (300 ms, or 800 ms once extended).
    public var deadlineUs: Int64
    public var front: FrontKind
    /// nil when the poll stopped before the reach check.
    public var reach: ReachNow?

    public init(elapsedUs: Int64, deadlineUs: Int64, front: FrontKind, reach: ReachNow?) {
        self.elapsedUs = elapsedUs
        self.deadlineUs = deadlineUs
        self.front = front
        self.reach = reach
    }
}

/// The engine as the client's handler sees it.
public protocol BringForwardRunner: AnyObject {
    func run(_ request: BringForwardRequest) -> BringForwardReport
    /// F185 (ADR 0051): the same run with a per-request stop. Every point that reads the engine's own stop (the
    /// checks, the re-check before the activate call, every poll of the wait) also reads `cancelled`, so a
    /// `task_cancel` for this request's task ends it at its next poll exactly like a stop, without `abort()`
    /// (which would refuse every later run). The default ignores `cancelled` (fakes that don't model it).
    func run(_ request: BringForwardRequest, cancelled: @escaping @Sendable () -> Bool) -> BringForwardReport
    /// Stop now and put the user back (idempotent; safe with nothing in flight).
    func abort()
    /// F053: the one bounded restore step for a hold (ungated; it only ever acts on `record`).
    func release(_ record: HoldRecord, movedAway: Bool) -> ReleaseResult
    /// True during the bring step (activate call through settle) and the restore step, never the hold.
    var inProgress: Bool { get }
}

extension BringForwardRunner {
    public func run(_ request: BringForwardRequest, cancelled: @escaping @Sendable () -> Bool)
        -> BringForwardReport
    {
        run(request)
    }
}
