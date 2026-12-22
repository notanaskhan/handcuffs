/// F101 (docs/sprints/F101.md § 0.5, Rev 2 R9, Rev 3; ADR 0032): Rehearsal or Live, for the status button.
///
/// The rule: Live while (the tree was spawned Live-capable, or it ever reported Live) and its process group is
/// not confirmed gone. A brain message can only raise the indicator, never lower it: `anyLiveReport` is sticky
/// for the tree's whole life, and `TreeFacts` is reset only when `GroupProbe` says the group is gone, never on
/// `ended` or the leader's exit (the client may still be alive). Nothing persists the mode. F120: `liveCapable`
/// is the spawned spec's `live` (only a switch model grant makes one; ADR 0063: the launch grants one, so the
/// app starts Live), so a Live tree shows Live from its spawn until its group is gone.
public enum Mode: String, Sendable, Equatable, CaseIterable {
    case rehearsal
    case live
}

public struct TreeFacts: Sendable, Equatable {
    public private(set) var liveCapable: Bool
    public private(set) var anyLiveReport: Bool

    /// What the app spawned.
    public init(spec: SessionSpec) {
        liveCapable = spec.live
        anyLiveReport = false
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
