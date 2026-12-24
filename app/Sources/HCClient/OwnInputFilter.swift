import Foundation
import HCInput
import HCReach
import HCStop

/// Phase A (ADR 0068 amendment 2026-12-24): `ScreenOwner`'s `isOurs` on the tap thread, never blocking. The
/// pointer is read at once (cheap); the window list and the keyboard-focus owner come from a snapshot at most
/// `maxAgeNs` old, refreshed on a utility queue once older than `refreshNs` (the AX focus read may take its 50 ms
/// deadline). Security pass HIGH 1: no snapshot, an older one, or an unknown read (no list, no pointer, no AX
/// focus) is never "ours": the input counts as the user's and the agent yields. The age counts from when the
/// reads began.
public final class OwnInputFilter: @unchecked Sendable {
    public static let refreshNs: Int64 = 50_000_000
    public static let maxAgeNs: Int64 = 100_000_000

    private let own: @Sendable () -> Set<Int32>
    private let pointer: @Sendable () -> InputPoint?
    private let windows: @Sendable () -> [WindowFacts]?
    private let focused: @Sendable () -> Int32?
    private let now: @Sendable () -> Int64
    private let selfPID: Int32
    private let refresh: @Sendable (@escaping @Sendable () -> Void) -> Void
    private let lock = NSLock()
    private var snapshot: (windows: [WindowFacts]?, focused: Int32?)?
    private var takenAt: Int64?
    private var refreshing = false

    /// `refresh` runs its work off the tap thread (production: a utility queue; tests: inline).
    public init(
        own: @escaping @Sendable () -> Set<Int32>, pointer: @escaping @Sendable () -> InputPoint?,
        windows: @escaping @Sendable () -> [WindowFacts]?, focused: @escaping @Sendable () -> Int32?,
        now: @escaping @Sendable () -> Int64, selfPID: Int32 = getpid(),
        refresh: @escaping @Sendable (@escaping @Sendable () -> Void) -> Void = { work in
            DispatchQueue.global(qos: .utility).async(execute: work)
        }
    ) {
        self.own = own
        self.pointer = pointer
        self.windows = windows
        self.focused = focused
        self.now = now
        self.selfPID = selfPID
        self.refresh = refresh
    }

    public func isOurs(_ kind: UserInputKind) -> Bool {
        let at = now()
        let start = lock.withLock { () -> Bool in
            let start = (takenAt.map { at - $0 >= Self.refreshNs } ?? true) && !refreshing
            if start { refreshing = true }
            return start
        }
        if start { refresh { [self] in take() } }
        let current = lock.withLock { () -> (windows: [WindowFacts]?, focused: Int32?)? in
            guard let takenAt, at - takenAt <= Self.maxAgeNs else { return nil }  // stale: the user's
            return snapshot
        }
        guard let current else { return false }
        return OwnWindows.userInputIsOurs(
            kind, pointer: kind == .mouse ? pointer() : nil, windows: current.windows,
            focusedPID: current.focused,
            own: own(), selfPID: selfPID)
    }

    private func take() {
        let at = now()  // before the reads: the snapshot is never younger than it says
        let fresh = (windows: windows(), focused: focused())
        lock.withLock {
            snapshot = fresh
            takenAt = at
            refreshing = false
        }
    }
}
