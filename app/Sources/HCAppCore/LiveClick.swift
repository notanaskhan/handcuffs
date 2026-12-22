/// F120 (contract § 0.3; spec S-6; ADR 0058): the click-source rule for turning the Live switch on (ADR 0063:
/// the app starts Live; this gates only the user's switch back from Rehearsal). Pure: the switch view (HCAppUI/LiveSwitchView) reads the facts off each real event;
/// this decides. Nothing in the app posts an event.
///
/// A press counts only when the mouse-down and the mouse-up are on the same control, the up is inside it, both
/// are single clicks, both events came from the HID system (CGEventTypes.h, macOS SDK 27.3:
/// `kCGEventSourceUnixProcessID` (41) == 0 and `kCGEventSourceStateID` (45) == `kCGEventSourceStateHIDSystemState`
/// (1)), carry no user data (42) and a pointer mouse subtype (7: 0, or 3 for a trackpad), and the tree is `.ready` (the agent is not mid-act).
/// A posted event carries its poster's pid or a non-HID state, so no handcuffs process (or any other poster) can
/// make one; a missing event is refused. Lowering Live (the Stop) needs none of this.
public enum LiveClick {
    public enum Control: Sendable, Equatable {
        case toggle  // the switch
    }

    /// What one mouse event says about where it came from. Read, never written.
    public struct Facts: Sendable, Equatable {
        public let sourcePid: Int64
        public let stateID: Int64
        public let userData: Int64
        public let subtype: Int64

        public init(sourcePid: Int64, stateID: Int64, userData: Int64, subtype: Int64) {
            self.sourcePid = sourcePid
            self.stateID = stateID
            self.userData = userData
            self.subtype = subtype
        }
    }

    public struct Press: Sendable, Equatable {
        public let control: Control
        public let inside: Bool
        public let facts: Facts?
        public let clickCount: Int

        public init(control: Control, inside: Bool, facts: Facts?, clickCount: Int) {
            self.control = control
            self.inside = inside
            self.facts = facts
            self.clickCount = clickCount
        }
    }

    /// `kCGEventSourceStateHIDSystemState` (CGEventTypes.h:483).
    public static let hidSystemState: Int64 = 1

    public static func isHuman(_ facts: Facts?) -> Bool {
        guard let facts else { return false }
        return facts.sourcePid == 0 && facts.stateID == hidSystemState && facts.userData == 0
            && ConfirmAssist.pointerSubtypes.contains(facts.subtype)  // music-fixes: 3 is a trackpad click
    }

    public static func decide(down: Press?, up: Press, phase: SessionHost.Phase) -> Control? {
        guard phase == .ready, let down, down.control == up.control, down.inside, up.inside else {
            return nil
        }
        guard down.clickCount == 1, up.clickCount == 1 else { return nil }
        guard isHuman(down.facts), isHuman(up.facts) else { return nil }
        return up.control
    }
}
