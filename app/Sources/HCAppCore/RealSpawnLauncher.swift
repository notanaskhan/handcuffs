import Darwin
import Dispatch
import Foundation

/// F101 (§ 3.1, Rev 2 R3/R5/R6; ADR 0032): spawns one session tree's brain.
///
/// - `posix_spawn` with `POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSID`: the brain leads a new session and
///   process group (pgid = its pid) with no controlling terminal, and inherits exactly fds 0-4: stdin/stdout/
///   stderr on /dev/null, the channel's brain end at 3 (`HC_APP_FD`) and the stop line's read end at 4
///   (`HC_APP_STOP_FD`). Every other app descriptor, the app's channel end and the stop line's write end
///   included, stays in the app. posix_spawn(2), posix_spawnattr_setflags(3) (Apple extensions), checked in the
///   CLT 27.3 SDK headers (sys/spawn.h: SETSID 0x0400, CLOEXEC_DEFAULT 0x4000).
/// - The app's ends are close-on-exec; the stop line's write end is non-blocking with `F_SETNOSIGPIPE`, the
///   channel end has `SO_NOSIGPIPE`, so a gone tree is EAGAIN/EPIPE, never a signal.
/// - `watchExit` uses a dispatch process source (`.exit`); it never reaps (the host reaps only once the group
///   is gone, so the pgid can't be reused under it). A leader that already exited before the source existed
///   is caught by a zombie check right after activation.
public struct RealSpawnLauncher: ProcessLauncher {
    public init() {}

    public enum LaunchError: Error, Equatable {
        case descriptors(Int32)
        case spawn(Int32)
    }

    public func launch(_ spec: SessionSpec) throws -> Launched {
        var pair: [Int32] = [-1, -1]
        guard socketpair(AF_UNIX, SOCK_STREAM, 0, &pair) == 0 else { throw LaunchError.descriptors(errno) }
        var line: [Int32] = [-1, -1]
        guard pipe(&line) == 0 else {
            close(pair[0])
            close(pair[1])
            throw LaunchError.descriptors(errno)
        }
        // Security review LOW: the brain's two ends are moved to fds >= 10 first, so the child's dup2 onto 3 and 4
        // can never clobber one with the other (e.g. a brain end that happened to be fd 4).
        guard let brainEnd = Self.high(pair[1]) else {  // `high` closed pair[1] either way
            for fd in [pair[0], line[0], line[1]] { close(fd) }
            throw LaunchError.descriptors(errno)
        }
        guard let stopRead = Self.high(line[0]) else {
            for fd in [pair[0], brainEnd, line[1]] { close(fd) }
            throw LaunchError.descriptors(errno)
        }
        let (appEnd, stopWrite) = (pair[0], line[1])
        for fd in [appEnd, brainEnd, stopRead, stopWrite] { _ = fcntl(fd, F_SETFD, FD_CLOEXEC) }
        var on: Int32 = 1
        _ = setsockopt(appEnd, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout<Int32>.size))
        _ = fcntl(stopWrite, F_SETNOSIGPIPE, 1)
        _ = fcntl(stopWrite, F_SETFL, fcntl(stopWrite, F_GETFL) | O_NONBLOCK)
        let pid: pid_t
        do {
            pid = try spawn(spec, brainEnd: brainEnd, stopRead: stopRead)
        } catch {
            for fd in [appEnd, brainEnd, stopRead, stopWrite] { close(fd) }
            throw error
        }
        close(brainEnd)
        close(stopRead)
        return Launched(pid: pid, channel: appEnd, stopWrite: stopWrite)
    }

    /// `fd` duplicated to the lowest free fd >= 10 (close-on-exec), the original closed; nil on failure.
    static func high(_ fd: Int32) -> Int32? {
        let moved = fcntl(fd, F_DUPFD_CLOEXEC, 10)
        close(fd)
        return moved >= 10 ? moved : nil
    }

    func spawn(_ spec: SessionSpec, brainEnd: Int32, stopRead: Int32) throws -> pid_t {
        var attr: posix_spawnattr_t?
        posix_spawnattr_init(&attr)
        defer { posix_spawnattr_destroy(&attr) }
        posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSID))
        var actions: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&actions)
        defer { posix_spawn_file_actions_destroy(&actions) }
        posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_addopen(&actions, 1, "/dev/null", O_WRONLY, 0)
        posix_spawn_file_actions_addopen(&actions, 2, "/dev/null", O_WRONLY, 0)
        posix_spawn_file_actions_adddup2(&actions, brainEnd, BrainEnvironment.channelFD)
        posix_spawn_file_actions_adddup2(&actions, stopRead, BrainEnvironment.stopFD)
        posix_spawn_file_actions_addinherit_np(&actions, BrainEnvironment.channelFD)
        posix_spawn_file_actions_addinherit_np(&actions, BrainEnvironment.stopFD)
        let argv = spec.arguments.map { strdup($0) } + [nil]
        defer { for pointer in argv { free(pointer) } }
        var pid: pid_t = 0
        // F107 (K1, R7): the envp holds the real keys and is wiped when the spawn returns; never the redacted
        // `BrainEnvironment` description.
        let result = spec.env.withEnvp { envp in
            posix_spawn(&pid, spec.brain.path, &actions, &attr, argv, envp)
        }
        guard result == 0 else { throw LaunchError.spawn(result) }
        return pid
    }

    public func watchExit(
        _ pid: pid_t, queue: DispatchQueue, _ handler: @escaping @Sendable () -> Void
    ) -> Cancellable {
        let token = Cancellable()
        let fired = Once()
        let source = DispatchSource.makeProcessSource(identifier: pid, eventMask: .exit, queue: queue)
        source.setEventHandler {
            source.cancel()
            if !token.isCancelled && fired.first() { handler() }
        }
        source.activate()
        queue.async {
            if Self.isZombieOrGone(pid) && !token.isCancelled && fired.first() {
                source.cancel()
                handler()
            }
        }
        return token
    }

    /// The process has exited (a zombie, or no such process).
    static func isZombieOrGone(_ pid: pid_t) -> Bool {
        var info = kinfo_proc()
        var size = MemoryLayout<kinfo_proc>.stride
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]
        guard sysctl(&mib, 4, &info, &size, nil, 0) == 0 else { return false }
        if size == 0 { return true }
        return info.kp_proc.p_stat == SZOMB
    }
}

final class Once: @unchecked Sendable {
    private let lock = NSLock()
    private var done = false

    func first() -> Bool {
        lock.withLock {
            defer { done = true }
            return !done
        }
    }
}
