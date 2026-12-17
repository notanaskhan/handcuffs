import AppKit

// F101 (docs/sprints/F101.md, ADR 0032): the menu-bar app. A supervisor of one session tree at a time (brain +
// client); it never posts input, reads AX, or holds a stop latch or Live state. Built into a dev bundle by
// `make app-dev` (app/Support/make-menubar-app.sh).
MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
}
