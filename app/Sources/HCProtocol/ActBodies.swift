// Action bodies (defs.schema.json): act, act_result, bring_forward, bring_forward_done.

public struct ActTarget: Codable, Sendable, Equatable {
    public var ref: String
    public var fingerprint: String
}

/// Carries the gate ticket the client recomputes (plan § 4.3).
public struct ActBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var decisionId: String
    public var ticket: String
    public var live: Bool
    public var app: AppTarget
    public var gen: Int64
    @Nullable public var target: ActTarget?
    public var args: ActArgs
}

/// Why an action was refused before it ran (the gate) — also used by bring_forward_done.
public enum RefusalReason: String, Codable, Sendable {
    case stale, stopped, unreachable
    case notArmed = "not_armed"
    case badTicket = "bad_ticket"
    case secureField = "secure_field"
    case focusChanged = "focus_changed"
    case wrongApp = "wrong_app"
}

/// act_result.reason: a refusal reason (status refused) or a failure reason (status failed).
public enum ActReason: String, Codable, Sendable {
    case stale, stopped, unreachable, timeout, unsupported
    case notArmed = "not_armed"
    case badTicket = "bad_ticket"
    case secureField = "secure_field"
    case focusChanged = "focus_changed"
    case wrongApp = "wrong_app"
    case noEffect = "no_effect"
    case axError = "ax_error"
}

public enum ActStatus: String, Codable, Sendable {
    case verified, failed, unverifiable, refused
}

public struct ActResultBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var status: ActStatus
    @Nullable public var reason: ActReason?
    @Nullable public var axError: Int?
    @Nullable public var readback: String?
    @Nullable public var actUs: Int64?
    @Nullable public var verifyUs: Int64?
}

public struct BringForwardBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var decisionId: String
    public var ticket: String
    public var app: AppTarget
    public var waitMs: Int
}

public enum BringForwardStatus: String, Codable, Sendable {
    case ok, timeout, refused, failed
}

public struct BringForwardDoneBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var status: BringForwardStatus
    @Nullable public var reason: RefusalReason?
    @Nullable public var homeBundleId: String?
    @Nullable public var reachUs: Int64?
    @Nullable public var returnUs: Int64?
}

extension BringForwardDoneBody {
    /// F052: the client builds its reply with this (no wire change).
    public init(
        actionID actionId: String, status: BringForwardStatus, reason: RefusalReason?, homeBundleId: String?,
        reachUs: Int64?, returnUs: Int64?
    ) {
        self.actionId = actionId
        self.status = status
        self.reason = reason
        self.homeBundleId = homeBundleId
        self.reachUs = reachUs
        self.returnUs = returnUs
    }
}
