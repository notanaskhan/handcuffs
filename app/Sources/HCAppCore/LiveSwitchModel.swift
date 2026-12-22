import Foundation

/// F120 (contract § 0.3, Rev 1 E6; spec S-6; ADR 0058), changed by ADR 0063 (human 2026-12-22: the app starts in
/// Live): the Live switch, as plain data. `HCAppUI.LivePanel` draws it; `HCMenuBar.LiveWiring` connects it to the
/// host.
///
/// - `launch()` asks for Live once per launch, before the first spawn (no click, no explanation). The host keeps
///   that grant for the session (Stop and crashes come back Live); nothing is stored, so every launch starts
///   Live again from here.
/// - A press in Rehearsal asks for Live only if `LiveClick.decide` accepts it (a real mouse-up in our own panel,
///   while the tree is ready). A press while Live is the switch to Rehearsal (lowering needs no click rule).
/// - Disabled with a reason while the current Rehearsal tree reports a `live_block`; a refused attempt's reason
///   (the launch's included) is a note under an enabled switch.

/// The switch's permission for the session's trees to be Live-capable. Only `LiveSwitchModel` makes one
/// (guardrail G-L4); only `SessionHost.goLive` takes one.
public struct LiveGrant: Sendable, Equatable {
    let id: Int  // internal memberwise init: only this module can make one
}

public final class LiveSwitchModel {
    public enum State: Sendable, Equatable {
        case rehearsal
        case unavailable(AppChannelCodec.LiveBlock)
        case turningOn
        case live
    }

    public enum Effect: Sendable, Equatable {
        case goLive(LiveGrant)
        case rehearsal
    }

    public private(set) var state: State = .rehearsal
    /// Why the last attempt didn't turn Live on (shown under an enabled switch), if it didn't.
    public private(set) var note: AppChannelCodec.LiveBlock?
    public private(set) var phase: SessionHost.Phase = .starting
    private var grants = 0
    private var launched = false

    public init() {}

    /// Whether a press can turn Live on now (the view greys the switch otherwise).
    public var enabled: Bool { state == .rehearsal && phase == .ready }

    /// ADR 0063: the launch's grant, once (the app calls it before the host's first spawn).
    public func launch() -> [Effect] {
        guard !launched else { return [] }
        launched = true
        return grant()
    }

    public func snapshot(_ snapshot: SessionHost.Snapshot) {
        phase = snapshot.phase
        note = snapshot.liveRefused
        if snapshot.mode == .live {
            state = .live
        } else if snapshot.liveRequested {
            state = .turningOn
        } else if let block = snapshot.liveBlock {
            state = .unavailable(block)
        } else {
            state = .rehearsal
        }
    }

    /// One press on the switch (`down` is its mouse-down, if any).
    public func click(down: LiveClick.Press?, up: LiveClick.Press) -> [Effect] {
        if state == .live {
            return up.control == .toggle && up.inside ? [.rehearsal] : []
        }
        guard state == .rehearsal, LiveClick.decide(down: down, up: up, phase: phase) == .toggle else {
            return []
        }
        return grant()
    }

    private func grant() -> [Effect] {
        grants += 1
        state = .turningOn
        return [.goLive(LiveGrant(id: grants))]
    }
}

/// F120: what the panel shows, from the model (fixed text only).
extension LiveSwitchModel {
    public var switchTitle: String { state == .live ? "Live: on" : "Live: off" }

    public var statusLine: String {
        switch state {
        case .live: AppText.liveOnLine
        case .turningOn: AppText.liveTurningOn
        case .unavailable(let block): AppText.liveBlocked(block)
        case .rehearsal: phase == .ready ? AppText.liveOffLine : AppText.liveNotReady
        }
    }

    public var noteLine: String? {
        guard state == .rehearsal, let note else { return nil }
        return AppText.liveRefusedNote(note)
    }
}
