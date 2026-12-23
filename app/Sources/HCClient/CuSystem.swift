import AppKit
import Dispatch
import Foundation
import HCProtocol
import HCReach
import HCStop

/// vision-p2 (ADR 0076): the real system closures behind `CuWorld`'s new routes. Built only by `CuWiring`;
/// compiled, never run by tests.
///
/// Apple docs (checked 2026-12-23):
/// https://developer.apple.com/documentation/appkit/nsworkspace/urlsforapplications(toopen:)-6bxcy (macOS 12+)
/// https://developer.apple.com/documentation/appkit/nsworkspace/open(_:withapplicationat:configuration:completionhandler:)
/// (macOS 10.15+)
/// https://developer.apple.com/documentation/appkit/nsworkspace/openconfiguration
enum CuSystem {
    static let openWaitSeconds = 2.0
    static let spotlightBundle = "com.apple.Spotlight"

    /// Whether `app` is one of the system's handlers for the web URL (a browser, never any app at all).
    static func opensURL(_ url: URL, _ app: URL) -> Bool {
        let want = app.standardizedFileURL.resolvingSymlinksInPath()
        return NSWorkspace.shared.urlsForApplications(toOpen: url).contains {
            $0.standardizedFileURL.resolvingSymlinksInPath() == want
        }
    }

    /// Opens the URL with exactly that app (activating it); waits for the answer at most `openWaitSeconds`.
    static func openURL(_ url: URL, _ app: URL) -> Bool {
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        configuration.addsToRecentItems = false
        let done = DispatchSemaphore(value: 0)
        let result = OpenResult()
        NSWorkspace.shared.open([url], withApplicationAt: app, configuration: configuration) { _, error in
            result.set(error == nil)
            done.signal()
        }
        guard done.wait(timeout: .now() + openWaitSeconds) == .success else { return false }
        return result.value
    }

    /// Spotlight's pid while one of its windows is on screen (a search panel at least 200 points wide).
    static func spotlight(_ workspace: SendableWorkspace) -> Int32? {
        let pids = Set(workspace.base.runningApps(bundleID: spotlightBundle).map(\.pid))
        guard !pids.isEmpty, let windows = workspace.base.windowsFrontToBack() else { return nil }
        return windows.first { window in
            pids.contains(window.ownerPID) && (window.alpha ?? 1) > 0 && window.bounds.w >= 200
        }?.ownerPID
    }

    /// The `user_activity` sender: while Live, the front app's bundle id (or "unknown") and the input's kind,
    /// on a utility queue (never on the tap thread).
    static func activitySender(
        isLive: @escaping @Sendable () -> Bool, front: @escaping @Sendable () -> String?,
        send: @escaping @Sendable (HCMessage) -> Void
    ) -> @Sendable (UserInputKind) -> Void {
        let queue = DispatchQueue(label: "handcuffs.cu.activity", qos: .utility)
        return { kind in
            queue.async {
                guard isLive() else { return }
                let bundle = front().flatMap { CuSystem.bundlePattern($0) ? $0 : nil } ?? "unknown"
                let body = UserActivityBody(bundleId: bundle, kind: kind == .key ? .key : .mouse)
                let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
                send(
                    HCMessage(
                        id: HCMessage.makeID(), agent: HCMessage.sessionAgent, tsNs: tsNs,
                        body: .userActivity(body)))
            }
        }
    }

    /// The wire's bundle id pattern (`^[A-Za-z0-9.-]{1,255}$`).
    static func bundlePattern(_ text: String) -> Bool {
        (1...255).contains(text.utf8.count)
            && text.unicodeScalars.allSatisfy {
                $0.isASCII && (CharacterSet.alphanumerics.contains($0) || $0 == "." || $0 == "-")
            }
    }
}

private final class OpenResult: @unchecked Sendable {
    private let lock = NSLock()
    private var ok = false

    func set(_ value: Bool) { lock.withLock { ok = value } }
    var value: Bool { lock.withLock { ok } }
}
