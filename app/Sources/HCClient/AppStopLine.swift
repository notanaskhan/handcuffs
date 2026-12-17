import Darwin
import Dispatch
import Foundation

/// F101 (docs/sprints/F101.md § 2.1, ADR 0032): the menu-bar app's stop line, in an app session tree.
///
/// The app makes one pipe per tree and writes a byte to it when the user picks Stop; `hc session` passes the read
/// end through to this client (`HC_APP_STOP_FD`, `pass_fds`) and never reads it. The line is single-purpose:
/// - any byte → `onStop()` (the client wires `StopTapMonitor.manualStop()`, the gesture's own path with source
///   `button`). Later bytes are harmless: the latch is one-shot.
/// - EOF (every write end closed: the app quit or crashed) → `onStop()`, then `onGone()` (the client leaves
///   through `SessionGuard`). This needs nothing from the brain, so it works while the brain hangs.
///
/// `take(environment:)` is strict: absent → nil (`hc run`: no change). Present but not all digits, below 3, not
/// an open FIFO, or not opened read-only → `.unusable` (the client then exits 2: a dead Stop must not run).
/// The variable is removed from the environment, and `FD_CLOEXEC` is set, so nothing this process might start
/// inherits it. The watcher holds no lock while calling out and owns no ledger, sink or posting API.
public final class AppStopLine: @unchecked Sendable {
    public static let variable = "HC_APP_STOP_FD"
    /// The client's exit when the app has gone (after the stop and release).
    public static let appGoneExit: Int32 = 0
    public static let unusableText = "handcuffs client: the app's stop line is unusable\n"
    public static let unusableExit: Int32 = 2
    static let chunk = 64

    public enum Taken: Equatable {
        case absent
        case unusable
        case line(Int32)
    }

    public let fd: Int32
    private var source: DispatchSourceRead?
    private let lock = NSLock()
    private var stopped = false

    init(fd: Int32) {
        self.fd = fd
    }

    /// Parses, checks and removes `HC_APP_STOP_FD`. `unset` is injectable so tests never touch the real env.
    public static func take(
        environment: [String: String], unset: (String) -> Void = { unsetenv($0) }
    ) -> Taken {
        guard let value = environment[variable] else { return .absent }
        unset(variable)
        guard !value.isEmpty, value.count <= 6, value.allSatisfy({ $0.isASCII && $0.isNumber }),
            let number = Int32(value), number >= 3
        else { return .unusable }
        var info = stat()
        guard fstat(number, &info) == 0, (info.st_mode & S_IFMT) == S_IFIFO else { return .unusable }
        let flags = fcntl(number, F_GETFL)
        guard flags >= 0, flags & O_ACCMODE == O_RDONLY else { return .unusable }
        guard fcntl(number, F_SETFD, FD_CLOEXEC) == 0 else { return .unusable }
        return .line(number)
    }

    public static func open(_ fd: Int32) -> AppStopLine { AppStopLine(fd: fd) }

    /// Starts watching on `queue`. `onStop` runs once (the first byte or EOF); `onGone` once, after EOF.
    public func watch(
        queue: DispatchQueue, onStop: @escaping @Sendable () -> Void, onGone: @escaping @Sendable () -> Void
    ) {
        let fd = self.fd
        let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: queue)
        // The handler keeps this line alive on purpose: one per process, watched until the process ends.
        source.setEventHandler { [self] in
            var buffer = [UInt8](repeating: 0, count: Self.chunk)
            let count = buffer.withUnsafeMutableBytes { read(fd, $0.baseAddress, Self.chunk) }
            if count < 0, errno == EINTR || errno == EAGAIN { return }
            fire(onStop)
            if count <= 0 {  // EOF (or an unreadable line): the app is gone
                lock.withLock { self.source }?.cancel()
                onGone()
            }
        }
        lock.withLock { self.source = source }
        source.activate()
    }

    private func fire(_ onStop: @Sendable () -> Void) {
        let first = lock.withLock {
            defer { stopped = true }
            return !stopped
        }
        if first { onStop() }
    }
}
