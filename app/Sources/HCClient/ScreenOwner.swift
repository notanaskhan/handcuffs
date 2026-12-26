import Foundation
import HCStop

/// vision-p2 (ADR 0076, docs/design/vision-first.md § 5): who owns the screen right now. The stop tap reports
/// every user key, click, move and scroll that isn't ours (our pid, or our event-source marker); this records
/// when, so the computer-use input can yield at once and wait for a typing pause before moving focus.
///
/// - `userActive(now)`: any user input in the last `yieldMs` (250 ms): the input is refused `user_active` before
///   any effect, and an input that is already running stops between effects.
/// - `typingPaused(now)`: no user key down for `typingPauseMs` (500 ms; human decision (a)): only then may a step
///   move keyboard focus to another app (launch, open_url, Spotlight, Spaces, a click on another app).
/// - `note` calls `notify` (the `user_activity` sender) at most once every `notifyEveryMs` (250 ms), so the
///   brain pauses its loop at once and resumes after 1.5 s without one. `notify` must not block (the tap thread).
/// - Phase A (ADR 0068 amendment 2026-12-24): input that went to one of handcuffs' own windows (`isOurs`, the
///   client's `OwnInputFilter`: a click on Housefly's card, a key in its task bar) is not the user taking over: it is
///   neither recorded nor told. `isOurs` must not block either.
public final class ScreenOwner: @unchecked Sendable {
    public static let yieldMs: Int64 = 250
    public static let typingPauseMs: Int64 = 500
    public static let notifyEveryMs: Int64 = 250

    private let now: @Sendable () -> Int64
    private let notify: @Sendable (UserInputKind) -> Void
    private let isOurs: @Sendable (UserInputKind) -> Bool
    private let lock = NSLock()
    private var lastInput: Int64?
    private var lastKey: Int64?
    private var lastNotified: Int64?
    /// fix-actions: each modifier now down (stop tap flagsChanged): whether that down was our marked event, and when.
    private var modifiersDown: [UInt16: (ours: Bool, at: Int64)] = [:]

    public init(
        now: @escaping @Sendable () -> Int64, notify: @escaping @Sendable (UserInputKind) -> Void = { _ in },
        isOurs: @escaping @Sendable (UserInputKind) -> Bool = { _ in false }
    ) {
        self.now = now
        self.notify = notify
        self.isOurs = isOurs
    }

    /// The stop tap's `onActivity` (tap thread): record, and maybe tell the brain.
    public func note(_ kind: UserInputKind) {
        if isOurs(kind) { return }
        let at = now()
        let tell = lock.withLock { () -> Bool in
            lastInput = at
            if kind == .key { lastKey = at }
            guard let last = lastNotified, at - last < Self.notifyEveryMs * 1_000_000 else {
                lastNotified = at
                return true
            }
            return false
        }
        if tell { notify(kind) }
    }

    public func userActive() -> Bool {
        let at = now()
        return lock.withLock { lastInput.map { at - $0 < Self.yieldMs * 1_000_000 } ?? false }
    }

    /// fix-actions (Hands): a modifier key's change from the stop tap (tap thread). A user down replaces ours.
    public func noteModifier(_ keycode: UInt16, down: Bool, ours: Bool) {
        let at = now()
        lock.withLock { modifiersDown[keycode] = down ? (ours, at) : nil }
    }

    /// fix-actions (Hands): true only when `keycode`'s last down was our own marked event, at least `ms` ago,
    /// with no user down since. A modifier the user pressed, or one never seen go down, is the user's.
    public func ourModifierHeld(_ keycode: UInt16, forMs ms: Int64) -> Bool {
        let at = now()
        return lock.withLock {
            guard let last = modifiersDown[keycode], last.ours else { return false }
            return at - last.at >= ms * 1_000_000
        }
    }

    public func typingPaused() -> Bool {
        let at = now()
        return lock.withLock { lastKey.map { at - $0 >= Self.typingPauseMs * 1_000_000 } ?? true }
    }
}
