import Darwin
import Dispatch
import Foundation

/// How signals are watched: ignore the default action, then a dispatch source. A seam so tests never send
/// a real signal to the test process.
public protocol SignalInstaller: Sendable {
    /// Sets the signal's disposition to `SIG_IGN`, so it no longer terminates the process.
    func ignore(_ signal: Int32)
    /// An activated source that runs `handler` on `queue` each time `signal` arrives. Keep it alive.
    func watch(_ signal: Int32, queue: DispatchQueue, handler: @escaping @Sendable () -> Void) -> AnyObject
}

/// The real installer: Apple's pattern from the Concurrency Programming Guide, "Monitoring Signals"
/// (`signal(SIGHUP, SIG_IGN)` "Make sure the signal does not terminate the application", then a
/// `DISPATCH_SOURCE_TYPE_SIGNAL` source), with `DispatchSource.makeSignalSource(signal:queue:)`, which is
/// created inactive until `activate()`.
/// https://developer.apple.com/documentation/dispatch/dispatchsource/makesignalsource(signal:queue:)
/// https://developer.apple.com/library/archive/documentation/General/Conceptual/ConcurrencyProgrammingGuide/GCDWorkQueues/GCDWorkQueues.html
public struct DispatchSignalInstaller: SignalInstaller {
    public init() {}

    public func ignore(_ signal: Int32) {
        Darwin.signal(signal, SIG_IGN)
    }

    public func watch(_ signal: Int32, queue: DispatchQueue, handler: @escaping @Sendable () -> Void)
        -> AnyObject
    {
        let source = DispatchSource.makeSignalSource(signal: signal, queue: queue)
        source.setEventHandler(handler: handler)
        source.activate()
        return source
    }
}

/// SIGTERM (the brain's `reap`), SIGINT, SIGHUP, SIGQUIT, SIGUSR1 and SIGUSR2 end the client through
/// `SessionGuard` (F033), exiting 128 + the signal number.
///
/// The handler runs on `queue`, a dispatch queue, never in signal context: Apple's guide says "there are
/// no restrictions on the functions you can call from your signal dispatch source's event handler", so it
/// may take the ledger lock, post the ups, write the held-input file and send on the bridge. No
/// `sigaction` handler function is installed anywhere (static scan), so none of our code runs in signal
/// context, where only async-signal-safe functions (sigaction(2)) would be allowed.
///
/// Limits: SIGKILL and SIGSTOP can't be caught (sigaction(2): EINVAL); signal sources can't watch SIGILL,
/// SIGBUS or SIGSEGV. A signal before `install` (just after the token is taken) gets the default action,
/// with nothing held yet; one between `ignore` and the source's activation is dropped. The held-input file
/// covers both at the next start.
public enum ExitSignals {
    public static let queueLabel = "handcuffs.signals"
    /// Every catchable signal whose default action would end the process without a release.
    public static let watched: [Int32] = [SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGUSR1, SIGUSR2]

    /// The installed sources, kept alive for the life of the process.
    private final class Sources: @unchecked Sendable {
        let lock = NSLock()
        var all: [AnyObject] = []
    }

    private static let retained = Sources()

    public static func install(
        _ signals: [Int32] = watched, queue: DispatchQueue = DispatchQueue(label: queueLabel),
        installer: SignalInstaller = DispatchSignalInstaller(),
        handler: @escaping @Sendable (Int32) -> Void
    ) {
        for signal in signals {
            installer.ignore(signal)
            let source = installer.watch(signal, queue: queue) { handler(signal) }
            retained.lock.withLock { retained.all.append(source) }
        }
    }

    /// The conventional exit status for a signal: 128 + its number.
    public static func exitCode(_ signal: Int32) -> Int32 { 128 + signal }
}
