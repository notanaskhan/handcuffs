import Foundation

/// Two Esc key-downs at most 1.0 s apart (inclusive) make exactly one stop.
///
/// - Auto-repeat Escs (holding Esc) are ignored: they neither open nor close a window.
/// - After a stop the window is cleared, so a third Esc opens a fresh window instead of firing again.
/// - Other keys between the two Escs do not clear the window. Stopping is the safe side.
/// - Not thread-safe; `StopController` serialises access.
public struct DoubleEscDetector {
    public static let escKeycode: Int64 = 53
    public static let window: TimeInterval = 1.0

    private let clock: @Sendable () -> TimeInterval
    private var pendingEsc: TimeInterval?

    /// `clock` must be monotonic (the default controller uses `ProcessInfo.systemUptime`).
    public init(clock: @escaping @Sendable () -> TimeInterval) {
        self.clock = clock
    }

    /// Returns true when this key completes a double-Esc.
    public mutating func observe(_ key: KeyDown) -> Bool {
        guard key.keycode == Self.escKeycode, !key.autorepeat else { return false }
        let now = clock()
        if let first = pendingEsc, now >= first, now - first <= Self.window {
            pendingEsc = nil
            return true
        }
        pendingEsc = now
        return false
    }
}
