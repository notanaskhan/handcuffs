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

/// F069 R2.3: a `quit` Apple Event never terminates the app directly: it goes to the session guard (release,
/// close, exit with `ClientExit.quitEvent`). Security review L2: when the quit is the session ending (the
/// event's `kAEQuitReason` is shut down, restart, log out or quit all), AppKit is told `.terminateLater`, so the
/// logout is never interrupted: the guard's own exit ends the process moments later. Any other quit
/// (`osascript … quit`) is cancelled; the guard still ends the session.
/// AERegistry.h: kAEQuitReason 'why?', "the reason the quit is being sent. The possible values are kAEQuitAll,
/// kAEShutDown, kAERestart, kAEReallyLogOut" ('quia', 'shut', 'rest', 'rlgo').
@MainActor
public final class OverlayAppDelegate: NSObject, NSApplicationDelegate {
    public static let sessionEndReasons: Set<UInt32> = Set(["quia", "shut", "rest", "rlgo"].map(fourCC))

    private let onQuit: @Sendable () -> Void
    private var asked = false

    public init(onQuit: @escaping @Sendable () -> Void) {
        self.onQuit = onQuit
    }

    public nonisolated static func fourCC(_ code: String) -> UInt32 {
        code.utf8.reduce(0) { ($0 << 8) | UInt32($1) }
    }

    /// `onQuit` once, however often asked; later for a session end, else cancel.
    public func quitRequested(reason: UInt32?) -> NSApplication.TerminateReply {
        if !asked {
            asked = true
            onQuit()
        }
        guard let reason, Self.sessionEndReasons.contains(reason) else { return .terminateCancel }
        return .terminateLater
    }

    public func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        quitRequested(reason: Self.quitReason(from: NSAppleEventManager.shared().currentAppleEvent))
    }

    /// The quit event's `kAEQuitReason`, as a parameter or an attribute; nil when absent.
    public nonisolated static func quitReason(from event: NSAppleEventDescriptor?) -> UInt32? {
        guard let event else { return nil }
        let keyword = AEKeyword(fourCC("why?"))
        let found =
            event.paramDescriptor(forKeyword: keyword) ?? event.attributeDescriptor(forKeyword: keyword)
        return found.map { $0.enumCodeValue }
    }

    public func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}
