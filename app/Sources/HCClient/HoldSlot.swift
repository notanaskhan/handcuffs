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
///   input (`noteTakeover`) sets it; the restore step then leaves everything alone.
public final class HoldSlot: Sendable {
    public struct Entry: Sendable, Equatable {
        public var record: HoldRecord
        public var armID: String
        public var movedAway: Bool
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
            slot = Entry(record: record, armID: armID, movedAway: false)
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
            if let held = slot, held.record.target.pid != pid { slot?.movedAway = true }
        }
    }

    /// The user pressed a key or the mouse while a hold exists: the user took over.
    public func noteTakeover() {
        entry.withLock { slot in
            if slot != nil { slot?.movedAway = true }
        }
    }

    public var isHolding: Bool { entry.withLock { $0 != nil } }
    public var movedAway: Bool { entry.withLock { $0?.movedAway ?? false } }

    static func same(_ lhs: String, _ rhs: String) -> Bool { Array(lhs.utf8) == Array(rhs.utf8) }
}
