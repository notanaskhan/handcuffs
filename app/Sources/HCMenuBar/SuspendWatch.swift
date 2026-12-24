import AppKit

/// ADR 0068 amendment 2026-12-24 (general-agent.md § 6): listening turns off when the Mac locks or sleeps, and
/// nothing here ever turns it back on (no wake handler). The workspace notifications are AppKit's
/// (NSWorkspace.h, macOS 27.3 SDK: NSWorkspaceWillSleepNotification, NSWorkspaceScreensDidSleepNotification,
/// NSWorkspaceSessionDidResignActiveNotification, all posted on `NSWorkspace.shared.notificationCenter`):
/// https://developer.apple.com/documentation/appkit/nsworkspace/willsleepnotification
/// https://developer.apple.com/documentation/appkit/nsworkspace/screensdidsleepnotification
/// https://developer.apple.com/documentation/appkit/nsworkspace/sessiondidresignactivenotification
/// A lock that leaves the screen on posts none of them, so the screen-lock distributed notification
/// ("com.apple.screenIsLocked", not in any SDK header: best effort, it only ever turns listening off) is watched too,
/// and so is the screen saver's start ("com.apple.screensaver.didstart", same caveat).
@MainActor
final class SuspendWatch {
    private var tokens: [(NotificationCenter, NSObjectProtocol)] = []

    init(onSuspend: @escaping @MainActor () -> Void) {
        let workspace = NSWorkspace.shared.notificationCenter
        let names: [Notification.Name] = [
            NSWorkspace.willSleepNotification, NSWorkspace.screensDidSleepNotification,
            NSWorkspace.sessionDidResignActiveNotification,
        ]
        for name in names {
            tokens.append(
                (
                    workspace,
                    workspace.addObserver(forName: name, object: nil, queue: .main) { _ in
                        MainActor.assumeIsolated { onSuspend() }
                    }
                ))
        }
        let distributed = DistributedNotificationCenter.default()
        // security pass MEDIUM (d): the screen saver can start with no lock and no display sleep
        for name in ["com.apple.screenIsLocked", "com.apple.screensaver.didstart"] {
            tokens.append(
                (
                    distributed,
                    distributed.addObserver(forName: Notification.Name(name), object: nil, queue: .main) {
                        _ in
                        MainActor.assumeIsolated { onSuspend() }
                    }
                ))
        }
    }

    func stop() {
        for (center, token) in tokens { center.removeObserver(token) }
        tokens = []
    }
}
