import Darwin
import Dispatch

/// F101 (§ 0.4): the app's signal handling, pinned by LifecycleGuardrailTests. SIGPIPE is ignored (a gone tree
/// is EPIPE, never a crash; each fd also has its own no-SIGPIPE flag). SIGTERM, SIGINT and SIGHUP are ignored
/// as dispositions and watched with dispatch sources on the main queue, so they start the same bounded quit as
/// the menu's Quit (Apple's "Monitoring Signals" pattern; no handler function ever runs in signal context).
enum AppSignals {
    nonisolated(unsafe) static var sources: [DispatchSourceSignal] = []

    @MainActor
    static func install(onQuit: @escaping @MainActor () -> Void) {
        for number in [SIGPIPE, SIGTERM, SIGINT, SIGHUP] {
            Darwin.signal(number, SIG_IGN)
            if number == SIGPIPE { continue }
            let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
            source.setEventHandler { MainActor.assumeIsolated { onQuit() } }
            source.activate()
            sources.append(source)
        }
    }
}
