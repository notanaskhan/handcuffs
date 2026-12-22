import Darwin
import Dispatch
import Foundation

/// F101 (§ 0.4): the app's signal handling, pinned by LifecycleGuardrailTests. SIGPIPE is ignored (a gone tree
/// is EPIPE, never a crash; each fd also has its own no-SIGPIPE flag). SIGTERM, SIGINT and SIGHUP are ignored
/// as dispositions and watched with dispatch sources on the main queue, so they start the same bounded quit as
/// the menu's Quit (Apple's "Monitoring Signals" pattern; no handler function ever runs in signal context).
/// F159 quit fix: the quit is handed to the run loop (`RunLoop.main.perform`), never run inside the dispatch
/// source's main-queue block. `terminate` answers `.terminateLater` and AppKit then spins a nested run loop
/// until the host replies; inside a main-queue block that nested loop can't drain the main queue, so the
/// host's reply (and its watchdog) never ran and SIGTERM left the app up after the tree was gone.
enum AppSignals {
    nonisolated(unsafe) static var sources: [DispatchSourceSignal] = []

    @MainActor
    static func install(onQuit: @escaping @MainActor () -> Void) {
        for number in [SIGPIPE, SIGTERM, SIGINT, SIGHUP] {
            Darwin.signal(number, SIG_IGN)
            if number == SIGPIPE { continue }
            let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
            source.setEventHandler {
                RunLoop.main.perform(inModes: [.default]) { MainActor.assumeIsolated { onQuit() } }
            }
            source.activate()
            sources.append(source)
        }
    }
}
