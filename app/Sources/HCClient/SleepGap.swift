import Darwin
import Synchronization

/// F049 (Rev 2 V4, ADR 0033): system sleep ends Live. Ticket expiry is mach uptime (the `ts_ns` domain),
/// which stops while the Mac sleeps, so a ticket would survive a sleep. `SleepGap` compares uptime with a
/// clock that keeps counting during sleep (`CLOCK_MONOTONIC_RAW`): the offset between them is recorded at
/// arm, and growth above `threshold` means the Mac slept (or woke) since. Read at every act and every
/// heartbeat; no notification or run loop is needed, so the first read after a wake sees it.
public final class SleepGap: Sendable {
    public static let thresholdNs: Int64 = 500_000_000
    private let uptime: @Sendable () -> Int64
    private let continuous: @Sendable () -> Int64
    private let base = Mutex<Int64?>(nil)

    public init(
        uptime: @escaping @Sendable () -> Int64 = {
            Int64(clamping: clock_gettime_nsec_np(CLOCK_UPTIME_RAW))
        },
        continuous: @escaping @Sendable () -> Int64 = {
            Int64(clamping: clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW))
        }
    ) {
        self.uptime = uptime
        self.continuous = continuous
    }

    /// Records the offset now (at arm). Later calls keep the first offset.
    public func mark() {
        let offset = continuous() - uptime()
        base.withLock { if $0 == nil { $0 = offset } }
    }

    /// True when the Mac slept since `mark()` (offset grew past the threshold). False before `mark()`.
    public func slept() -> Bool {
        guard let start = base.withLock({ $0 }) else { return false }
        return (continuous() - uptime()) - start > Self.thresholdNs
    }
}
