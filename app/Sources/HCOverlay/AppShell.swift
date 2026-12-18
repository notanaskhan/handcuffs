import AppKit
import CoreGraphics
import Foundation

/// F069 (Rev 2 R2.3-R2.5): the process-level AppKit calls the overlay host makes, behind a protocol so tests
/// record them instead (no test creates an application or runs its loop).
public protocol AppShell: AnyObject, Sendable {
    /// A window-server session exists (false over ssh or in a headless runner).
    func hasWindowServerSession() -> Bool
    /// `NSApplication.shared`, the `.accessory` policy and the quit delegate; false if the policy was refused.
    func becomeAccessory(onQuit: @escaping @Sendable () -> Void) -> Bool
    func beginActivity(options: ProcessInfo.ActivityOptions, reason: String) -> any NSObjectProtocol
    /// The AppKit main loop (the GCD main queue is drained by it).
    func run() -> Never
    /// No AppKit: the main queue only, as before F069.
    func parkWithoutAppKit() -> Never
}

/// The real shell. Called on the main thread only (prepare runs in the client's handlers factory, on main).
public final class RealAppShell: AppShell, @unchecked Sendable {
    /// `NSApplication.delegate` is weak: the shell keeps it.
    private var delegate: OverlayAppDelegate?

    public init() {}

    public func hasWindowServerSession() -> Bool {
        CGSessionCopyCurrentDictionary() != nil
    }

    public func becomeAccessory(onQuit: @escaping @Sendable () -> Void) -> Bool {
        MainActor.assumeIsolated {
            let app = NSApplication.shared
            guard app.setActivationPolicy(.accessory) else { return false }
            let delegate = OverlayAppDelegate(onQuit: onQuit)
            self.delegate = delegate
            app.delegate = delegate
            return true
        }
    }

    public func beginActivity(options: ProcessInfo.ActivityOptions, reason: String) -> any NSObjectProtocol {
        ProcessInfo.processInfo.beginActivity(options: options, reason: reason)
    }

    public func run() -> Never {
        MainActor.assumeIsolated { NSApplication.shared.run() }
        dispatchMain()  // run() returns only if stopped; nothing here stops it
    }

    public func parkWithoutAppKit() -> Never {
        dispatchMain()
    }
}

/// F069 R2.3: a `quit` Apple Event (logout, `osascript … quit`) never terminates the app directly: it goes to
/// the session guard (release, close, exit with `ClientExit.quitEvent`), and AppKit is told to cancel.
@MainActor
public final class OverlayAppDelegate: NSObject, NSApplicationDelegate {
    private let onQuit: @Sendable () -> Void
    private var asked = false

    public init(onQuit: @escaping @Sendable () -> Void) {
        self.onQuit = onQuit
    }

    /// `onQuit` once, however often asked; always cancel.
    public func quitRequested() -> NSApplication.TerminateReply {
        if !asked {
            asked = true
            onQuit()
        }
        return .terminateCancel
    }

    public func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        quitRequested()
    }

    public func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}
