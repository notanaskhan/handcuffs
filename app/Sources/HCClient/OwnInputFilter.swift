import Foundation
import HCInput
import HCReach
import HCStop

/// Phase A (ADR 0068 amendment 2026-12-24): `ScreenOwner`'s `isOurs` on the tap thread, never blocking. The
/// pointer is read at once (cheap); the window list and the keyboard-focus owner come from a snapshot at most
/// `refreshNs` old, refreshed on a utility queue (the AX focus read may take its 50 ms deadline). No snapshot
/// yet: nothing is ours (the safe side: the input counts as the user's).
public final class OwnInputFilter: @unchecked Sendable {
    public static let refreshNs: Int64 = 100_000_000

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
        guard let current = lock.withLock({ snapshot }) else { return false }
        return OwnWindows.userInputIsOurs(
            kind, pointer: kind == .mouse ? pointer() : nil, windows: current.windows,
            focusedPID: current.focused,
            own: own(), selfPID: selfPID)
    }

    private func take() {
        let fresh = (windows: windows(), focused: focused())
        let at = now()
        lock.withLock {
            snapshot = fresh
            takenAt = at
            refreshing = false
        }
    }
}
