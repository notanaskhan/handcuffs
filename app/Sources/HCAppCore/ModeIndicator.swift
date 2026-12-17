/// F101 (docs/sprints/F101.md § 0.5, Rev 2 R9, Rev 3; ADR 0032): Rehearsal or Live, for the status button.
///
/// The rule: Live while (the tree was spawned Live-capable, or it ever reported Live) and its process group is
/// not confirmed gone. A brain message can only raise the indicator, never lower it: `anyLiveReport` is sticky
/// for the tree's whole life, and `TreeFacts` is reset only when `GroupProbe` says the group is gone, never on
/// `ended` or the leader's exit (the client may still be alive). Nothing persists the mode, so every launch and
/// relaunch starts in Rehearsal. In F101 `liveCapable` is always false: `SessionSpec` has no Live field (F120
/// adds one with its own review).
public enum Mode: String, Sendable, Equatable, CaseIterable {
    case rehearsal
    case live
}

public struct TreeFacts: Sendable, Equatable {
    public private(set) var liveCapable: Bool
    public private(set) var anyLiveReport: Bool

    /// What the app spawned. There is no Live-capable spec in F101.
    public init(spec: SessionSpec) {
        liveCapable = false
        anyLiveReport = false
        _ = spec
    }

    /// Only ever raises.
    public mutating func saw(mode: Mode) {
        if mode == .live { anyLiveReport = true }
    }
}

public enum ModeIndicator {
    /// `facts` nil: no tree is known (none spawned yet, or the last one's group was confirmed gone).
    public static func mode(_ facts: TreeFacts?, confirmedGone: Bool) -> Mode {
        guard let facts, !confirmedGone else { return .rehearsal }
        return facts.liveCapable || facts.anyLiveReport ? .live : .rehearsal
    }
}
