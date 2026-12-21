import Foundation

/// F120 (contract § 0.3, Rev 1 E6; spec S-6; ADR 0057): the Live switch, as plain data. `HCAppUI.LivePanel`
/// draws it; `HCMenuBar.LiveWiring` connects it to the host.
///
/// - Every launch shows Rehearsal: the state follows the host's snapshot, and Live is never stored. The only
///   stored fact is that the first-time explanation was seen (`LiveExplanationStore`).
/// - A press changes anything only if `LiveClick.decide` accepts it (a real mouse-up in our own panel, while
///   the tree is ready). The first time, the switch shows the explanation; its "Turn on Live" asks for Live,
///   Cancel keeps Rehearsal. Later, one press asks for Live.
/// - Asking for Live is a `LiveGrant` (made only here) for `SessionHost.goLive`. While Live, a press on the
///   switch is the Stop (lowering needs no click rule).
/// - Disabled with a reason while the current Rehearsal tree reports a `live_block`; a refused attempt's reason
///   is a note under an enabled switch.

/// The switch's one-shot permission for the next spawn to be Live-capable. Only `LiveSwitchModel` makes one
/// (guardrail G-L4); only `SessionHost.goLive` takes one.
public struct LiveGrant: Sendable, Equatable {
    let id: Int

    init(id: Int) { self.id = id }
}

/// The one stored Live-related fact: the explanation was seen (never Live itself).
public protocol LiveExplanationStore: AnyObject {
    var explanationSeen: Bool { get }
    func markSeen()
}

/// UserDefaults-backed (the app's own domain), key `HCLiveExplanationSeen` only.
public final class DefaultsExplanationStore: LiveExplanationStore {
    public static let key = "HCLiveExplanationSeen"
    let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    public var explanationSeen: Bool { defaults.bool(forKey: Self.key) }

    public func markSeen() { defaults.set(true, forKey: Self.key) }
}

public final class LiveSwitchModel {
    public enum State: Sendable, Equatable {
        case rehearsal
        case unavailable(AppChannelCodec.LiveBlock)
        case explaining
        case turningOn
        case live
    }

    public enum Effect: Sendable, Equatable {
        case goLive(LiveGrant)
        case stop
    }

    let store: LiveExplanationStore
    public private(set) var state: State = .rehearsal
    /// Why the last attempt didn't turn Live on (shown under an enabled switch), if it didn't.
    public private(set) var note: AppChannelCodec.LiveBlock?
    public private(set) var phase: SessionHost.Phase = .starting
    private var explaining = false
    private var grants = 0

    public init(store: LiveExplanationStore) { self.store = store }

    /// Whether a press can turn Live on now (the view greys the switch otherwise).
    public var enabled: Bool { state == .rehearsal && phase == .ready }

    public func snapshot(_ snapshot: SessionHost.Snapshot) {
        phase = snapshot.phase
        note = snapshot.liveRefused
        if snapshot.mode == .live {
            explaining = false
            state = .live
        } else if snapshot.liveRequested {
            state = .turningOn
        } else if let block = snapshot.liveBlock {
            explaining = false
            state = .unavailable(block)
        } else {
            state = explaining ? .explaining : .rehearsal
        }
    }

    /// One press on the switch or on "Turn on Live" (`down` is the same control's mouse-down, if any).
    public func click(down: LiveClick.Press?, up: LiveClick.Press) -> [Effect] {
        if state == .live {
            return up.control == .toggle && up.inside ? [.stop] : []
        }
        guard let control = LiveClick.decide(down: down, up: up, phase: phase) else { return [] }
        switch (state, control) {
        case (.rehearsal, .toggle):
            guard store.explanationSeen else {
                explaining = true
                state = .explaining
                return []
            }
            return grant()
        case (.explaining, .turnOn):
            store.markSeen()
            explaining = false
            return grant()
        default:
            return []
        }
    }

    /// The explanation's Cancel: Rehearsal stays, nothing is stored.
    public func cancel() {
        guard state == .explaining else { return }
        explaining = false
        state = .rehearsal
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
        case .explaining, .rehearsal: phase == .ready ? AppText.liveOffLine : AppText.liveNotReady
        }
    }

    public var noteLine: String? {
        guard state == .rehearsal || state == .explaining, let note else { return nil }
        return AppText.liveRefusedNote(note)
    }

    public var showsExplanation: Bool { state == .explaining }
}
