import Darwin
import Dispatch
import Foundation

/// F101 seams for `SessionHost` and `QuitSequence`: time, processes and process groups. Real implementations
/// below; tests use fakes (manual clock, scripted launcher and group), so no test waits on real time to decide.

/// Runs work later on the host's queue. `cancel()` on the returned token makes it a no-op.
public protocol Scheduler: Sendable {
    func after(_ seconds: Double, _ work: @escaping @Sendable () -> Void) -> Cancellable
}

public final class Cancellable: @unchecked Sendable {
    private let lock = NSLock()
    private var cancelled = false

    public init() {}

    public func cancel() { lock.withLock { cancelled = true } }
    public var isCancelled: Bool { lock.withLock { cancelled } }
}

public struct DispatchScheduler: Scheduler {
    let queue: DispatchQueue

    public init(queue: DispatchQueue) { self.queue = queue }

    public func after(_ seconds: Double, _ work: @escaping @Sendable () -> Void) -> Cancellable {
        let token = Cancellable()
        queue.asyncAfter(deadline: .now() + seconds) {
            if !token.isCancelled { work() }
        }
        return token
    }
}

/// Group emptiness (Rev 3, ADR 0032). `killpg(pgid, 0)`: 0 → alive; ESRCH → gone; EPERM → gone only after the
/// leader's exit source fired (the only member left is the unreaped zombie leader; the tree is all same-uid
/// and holds no setuid member), else alive; anything else → alive (fail closed).
public enum GroupState: Sendable, Equatable {
    case alive
    case gone
}

public protocol GroupControl: Sendable {
    /// `killpg(pgid, 0)`'s result: 0 or the errno.
    func probeErrno(_ pgid: pid_t) -> Int32
    /// `killpg(pgid, sig)`.
    func send(_ sig: Int32, toGroup pgid: pid_t)
    /// `waitpid(pid, WNOHANG)`: the exit code (or 128 + signal) once reaped, nil if not yet.
    func reap(_ pid: pid_t) -> Int32?
}

public enum GroupProbe {
    public static func state(errno code: Int32, leaderExited: Bool) -> GroupState {
        switch code {
        case 0: .alive
        case ESRCH: .gone
        case EPERM: leaderExited ? .gone : .alive
        default: .alive
        }
    }
}

public struct RealGroupControl: GroupControl {
    public init() {}

    public func probeErrno(_ pgid: pid_t) -> Int32 {
        killpg(pgid, 0) == 0 ? 0 : errno
    }

    public func send(_ sig: Int32, toGroup pgid: pid_t) {
        _ = killpg(pgid, sig)
    }

    public func reap(_ pid: pid_t) -> Int32? {
        var status: Int32 = 0
        let got = waitpid(pid, &status, WNOHANG)
        guard got == pid else { return got < 0 ? -1 : nil }
        let low = status & 0x7f
        return low == 0 ? (status >> 8) & 0xff : 128 + low
    }
}

/// A spawned tree's leader (the brain): its pid (= its pgid, POSIX_SPAWN_SETSID) and the app's ends.
public struct Launched: Sendable {
    public let pid: pid_t
    public let channel: Int32  // the app's end of the socketpair
    public let stopWrite: Int32  // the stop line's write end

    public init(pid: pid_t, channel: Int32, stopWrite: Int32) {
        self.pid = pid
        self.channel = channel
        self.stopWrite = stopWrite
    }
}

public protocol ProcessLauncher: Sendable {
    func launch(_ spec: SessionSpec) throws -> Launched
    /// Calls `handler` on `queue` once the process has exited (not reaped). Returns a token to cancel.
    func watchExit(_ pid: pid_t, queue: DispatchQueue, _ handler: @escaping @Sendable () -> Void)
        -> Cancellable
}

/// F101 (M35b): what the menu's actionable items drive. `SessionHost` is the one real conformer; the app wires
/// the menu to it through `MenuActions(control:quit:)` (HCAppUI), which tests drive with a recording fake.
public protocol SessionControl: AnyObject {
    func stop()
    func retry()
}

extension SessionHost: SessionControl {}

/// Time for the host's bookkeeping (the crash window, the watchdog's deadlines).
public protocol HostClock: Sendable {
    var now: Double { get }
}

extension DispatchScheduler: HostClock {
    public var now: Double { ProcessInfo.processInfo.systemUptime }
}
