import Dispatch
import HCReach
import Synchronization

/// F053 (contract docs/sprints/F053.md Rev 3 §§ 3.1–3.3, ADR 0037): the one hold of this process. The bring
/// step's `HoldRecord` lives here until exactly one release path takes it.
///
/// - `store` fails when a hold already exists (a second bring is `busy`), and unless Live is on and the hold's
///   arm id is the accepted one: a hold never outlives its Live period. A client has one connection, and peer
///   loss ends Live, so Live covers the connection too. On failure the caller restores at once.
/// - `take` removes the record once: concurrent releases (abort, `bring_back`, disarm) act at most once.
/// - `movedAway` is sticky for the hold: any frontmost read that names another app (`noteFront`) or any user
///   input (`noteTakeover`) sets it; acts are then refused and a `bring_back` leaves everything alone.
/// - A stop (security review L5a; the human's R1 decision: home comes back on ANY stop): user input that came
///   no earlier than `stopGraceNs` before the stop is the stop gesture itself (Esc Esc, the Stop click), not a
///   takeover, so the stop's release still restores home under the restore step's own conditions.
public final class HoldSlot: Sendable {
    /// The stop gesture's window: the double-Esc (within 1 s) and a menu-bar Stop click (open, then choose).
    public static let stopGraceNs: UInt64 = 3_000_000_000

    public struct Entry: Sendable, Equatable {
        public var record: HoldRecord
        public var armID: String
        public var frontMoved = false
        /// The earliest user key or click during the hold (uptime ns), if any.
        public var firstInputNs: UInt64?

        public var movedAway: Bool { frontMoved || firstInputNs != nil }

        /// For the restore step: a `bring_back` (nil) counts any input; a stop at `stoppedAtNs` forgives input
        /// that came within `stopGraceNs` before it (the gesture), never a frontmost switch.
        public func movedAway(stoppedAtNs: UInt64?) -> Bool {
            if frontMoved { return true }
            guard let first = firstInputNs else { return false }
            guard let stop = stoppedAtNs else { return true }
            return stop > first && stop - first > HoldSlot.stopGraceNs
        }
    }

    private let entry = Mutex<Entry?>(nil)
    private let isLive: @Sendable () -> Bool
    private let armTag: ArmTag

    public init(isLive: @escaping @Sendable () -> Bool, armTag: ArmTag) {
        self.isLive = isLive
        self.armTag = armTag
    }

    /// Stores the hold. False (and nothing stored) if one exists, Live is off, or `armID` isn't this Live
    /// period's. Live is read inside the lock, so a stop that ended Live first is never missed.
    public func store(_ record: HoldRecord, armID: String) -> Bool {
        entry.withLock { slot in
            guard slot == nil, isLive(), armTag.matches(armID) else { return false }
            slot = Entry(record: record, armID: armID)
            return true
        }
    }

    /// Removes and returns the hold, once. With `agent` and `actionID`, only a matching hold is taken.
    public func take(agent: String? = nil, actionID: String? = nil) -> Entry? {
        entry.withLock { slot in
            guard let held = slot else { return nil }
            if let agent, !Self.same(agent, held.record.agent) { return nil }
            if let actionID, !Self.same(actionID, held.record.actionID) { return nil }
            slot = nil
            return held
        }
    }

    /// A frontmost read during the hold: another app named (unknown never counts) marks the hold moved away.
    public func noteFront(_ pid: Int32?) {
        guard let pid else { return }
        entry.withLock { slot in
            if let held = slot, held.record.target.pid != pid { slot?.frontMoved = true }
        }
    }

    /// The user pressed a key or the mouse while a hold exists: the user took over (unless a stop follows
    /// within the grace: then it was the stop gesture). The earliest input is kept.
    public func noteTakeover(atNs: UInt64 = DispatchTime.now().uptimeNanoseconds) {
        entry.withLock { slot in
            if slot != nil, slot?.firstInputNs == nil { slot?.firstInputNs = atNs }
        }
    }

    public var isHolding: Bool { entry.withLock { $0 != nil } }
    public var movedAway: Bool { entry.withLock { $0?.movedAway ?? false } }

    static func same(_ lhs: String, _ rhs: String) -> Bool { Array(lhs.utf8) == Array(rhs.utf8) }
}
