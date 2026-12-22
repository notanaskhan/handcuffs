// Action bodies (defs.schema.json): act, act_result, bring_forward, bring_forward_done, bring_back,
// bring_back_done.

public struct ActTarget: Codable, Sendable, Equatable {
    public var ref: String
    public var fingerprint: String

    public init(ref: String, fingerprint: String) {
        self.ref = ref
        self.fingerprint = fingerprint
    }
}

/// Carries the gate ticket the client recomputes (plan § 4.3).
public struct ActBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var decisionId: String
    public var ticket: String
    public var live: Bool
    /// F049: the `arm` this ticket belongs to (one Live period); the client compares it with its ArmTag.
    public var armId: String
    /// F049: mach uptime ns (the `ts_ns` domain); refused after it, or when more than the TTL ahead.
    public var expiresNs: Int64
    public var app: AppTarget
    public var gen: Int64
    @Nullable public var target: ActTarget?
    /// F049: the focused row's fingerprint the gate judged (keys/insert), or nil.
    @Nullable public var focusFp: String?
    public var args: ActArgs
    /// F185 (v1.9, ADR 0051): the task epoch, covered by the ticket MAC; refused at or below the agent's fence.
    public var taskSeq: Int64
}

/// Why an action was refused before it ran (the gate) — also used by bring_forward_done.
public enum RefusalReason: String, Codable, Sendable {
    case stale, stopped, unreachable
    case notArmed = "not_armed"
    case badTicket = "bad_ticket"
    case secureField = "secure_field"
    case focusChanged = "focus_changed"
    case wrongApp = "wrong_app"
    // F049 (protocol v1.3)
    case expired, replayed, busy
    case privateMode = "private_mode"
    case replaced  // F185 (v1.9): the act's task was replaced (task fence)
}

/// act_result.reason: a refusal reason (status refused) or a failure reason (status failed).
public enum ActReason: String, Codable, Sendable {
    case stale, stopped, unreachable, timeout, unsupported
    case notArmed = "not_armed"
    case badTicket = "bad_ticket"
    case secureField = "secure_field"
    case focusChanged = "focus_changed"
    case wrongApp = "wrong_app"
    case expired, replayed, busy
    case privateMode = "private_mode"
    case replaced  // F185 (v1.9)
    case noEffect = "no_effect"
    case axError = "ax_error"
    case mismatch  // F058 (v1.6): the field changed, but not to the expected text
}

public enum ActStatus: String, Codable, Sendable {
    case verified, failed, unverifiable, refused
}

/// F062 (v1.8, ADR 0048): where an insert's text landed, in UTF-16 units, proven right after the write.
/// Numbers only; never text from the app.
public struct InsertedRange: Codable, Sendable, Equatable {
    public var location: Int
    public var length: Int

    public init(location: Int, length: Int) {
        self.location = location
        self.length = length
    }
}

/// pointer-click (v1.13, ADR 0071): which rung of the tap's click ladder acted. Closed values only; null for a
/// refusal, for every other verb, and when nothing was tried.
public enum ClickVia: String, Codable, Sendable, CaseIterable {
    case press
    case ancestorPress = "ancestor_press"
    case select
    case showMenu = "show_menu"
    case pick
    case focus
    case pointer
}

public struct ActResultBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var status: ActStatus
    @Nullable public var reason: ActReason?
    @Nullable public var axError: Int?
    @Nullable public var readback: String?
    @Nullable public var actUs: Int64?
    @Nullable public var verifyUs: Int64?
    /// F062 (v1.8): only with `verified` (the schema and `HCMessage.actResult` both hold it).
    @Nullable public var range: InsertedRange?
    /// pointer-click (v1.13): the click-ladder rung that acted; never on `refused`.
    @Nullable public var via: ClickVia?
}

public struct BringForwardBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var decisionId: String
    public var ticket: String
    public var armId: String
    public var expiresNs: Int64
    public var app: AppTarget
    public var waitMs: Int
    /// F053 (v1.5, ADR 0037): keep the target in front until `bring_back`; covered by the ticket MAC.
    public var hold: Bool
    /// F185 (v1.9, ADR 0051): the task epoch, covered by the ticket MAC.
    public var taskSeq: Int64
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

/// F053 (v1.5, ADR 0037): the brain ends a bring-forward hold. No ticket, no bundle id.
public struct BringBackBody: Codable, Sendable, Equatable {
    public var actionId: String

    public init(actionID actionId: String) {
        self.actionId = actionId
    }
}

public enum BringBackStatus: String, Codable, Sendable {
    case restored
    case leftAlone = "left_alone"
    case none
}

/// Why a hold ended without activating home (closed set; never free text).
public enum BringBackReason: String, Codable, Sendable {
    case userMoved = "user_moved"
    case secureInput = "secure_input"
    case homeGone = "home_gone"
    case unknownFront = "unknown_front"
}

/// `reason` is set iff `left_alone`, `return_us` iff `restored` (the schema's rules). The client builds one only
/// through the three constructors below, so the rules hold by construction. Never a bundle id.
public struct BringBackDoneBody: Codable, Sendable, Equatable {
    public var actionId: String
    public var status: BringBackStatus
    @Nullable public var reason: BringBackReason?
    @Nullable public var returnUs: Int64?

    private init(actionId: String, status: BringBackStatus, reason: BringBackReason?, returnUs: Int64?) {
        self.actionId = actionId
        self.status = status
        self.reason = reason
        self.returnUs = returnUs
    }

    public static func restored(actionID: String, returnUs: Int64) -> BringBackDoneBody {
        BringBackDoneBody(actionId: actionID, status: .restored, reason: nil, returnUs: max(0, returnUs))
    }

    public static func leftAlone(actionID: String, reason: BringBackReason) -> BringBackDoneBody {
        BringBackDoneBody(actionId: actionID, status: .leftAlone, reason: reason, returnUs: nil)
    }

    public static func none(actionID: String) -> BringBackDoneBody {
        BringBackDoneBody(actionId: actionID, status: .none, reason: nil, returnUs: nil)
    }
}
