/// fix-f053-activation D5: what each frontmost source answered during one bring step (numbers only; ADR 0024).
/// `target*` and `home*` are the per-app `AXFrontmost` answers; `wide*` the system-wide focused-app read, counted
/// only when it was asked (the per-app answers didn't settle it). One `polls` per frontmost decision.
public struct FrontReads: Sendable, Equatable {
    public var polls = 0
    public var targetYes = 0
    public var targetNo = 0
    public var targetUnknown = 0
    public var homeYes = 0
    public var homeNo = 0
    public var homeUnknown = 0
    public var wideTarget = 0
    public var wideHome = 0
    public var wideOther = 0
    public var wideUnknown = 0

    public init() {}

    mutating func note(target: Bool?, home: Bool?, wide: FrontKind?) {
        polls += 1
        switch target {
        case true?: targetYes += 1
        case false?: targetNo += 1
        case nil: targetUnknown += 1
        }
        switch home {
        case true?: homeYes += 1
        case false?: homeNo += 1
        case nil: homeUnknown += 1
        }
        switch wide {
        case nil: break
        case .target?: wideTarget += 1
        case .home?: wideHome += 1
        case .other?: wideOther += 1
        case .unknown?: wideUnknown += 1
        }
    }
}

extension BringForwardOutcome {
    /// A closed code for logs (no app names): `ok`, `already_reachable`, `timed_out`, `failed_<reason>`,
    /// `refused_<reason>`.
    public var code: String {
        switch self {
        case .ok: "ok"
        case .alreadyReachable: "already_reachable"
        case .timedOut: "timed_out"
        case .failed(let failure): "failed_\(failure.rawValue)"
        case .refused(let refusal):
            switch refusal {
            case .stopped: "refused_stopped"
            case .notTrusted: "refused_not_trusted"
            case .notRunning: "refused_not_running"
            case .unreachable: "refused_unreachable"
            case .hidden: "refused_hidden"
            case .notActivatable: "refused_not_activatable"
            case .ownApp: "refused_own_app"
            case .noHome: "refused_no_home"
            case .targetIsFrontmost: "refused_target_is_frontmost"
            case .userSwitched: "refused_user_switched"
            }
        }
    }
}
