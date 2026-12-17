import Foundation

/// F180 (contract § 0.4, Rev 2 R10/R11; launch.md L17): which app a typed task works in.
///
/// The target is the app that was frontmost when the bar was asked to open (captured before anything is shown),
/// offered only if it is a regular app with a usable bundle id and is not handcuffs. The user may pick another
/// running app from the same filtered list. At submit the full rule runs again on the chosen app (a stale list
/// can point at us or at an app that quit). The brain re-resolves and its gate still hard-denies self-targets
/// (S-3): this filter is convenience, not the safety boundary.
public struct TaskApp: Sendable, Equatable {
    public let pid: Int32
    public let bundleID: String
    public let name: String
    public let isRegular: Bool

    public init(pid: Int32, bundleID: String, name: String, isRegular: Bool) {
        self.pid = pid
        self.bundleID = bundleID
        self.name = name
        self.isRegular = isRegular
    }
}

/// The running apps, as the task bar sees them (NSWorkspace in the app; a fake in tests). Read-only.
public protocol TaskWorkspace: AnyObject {
    func frontmost() -> TaskApp?
    func running() -> [TaskApp]
    func isRunning(_ app: TaskApp) -> Bool
}

public enum TaskTarget {
    /// The F101 placeholder bundle id (F158 sets the real one); always ours, whatever Bundle.main says.
    public static let placeholderID = "dev.handcuffs.app"
    public static let maxChoices = 30

    public enum Refusal: Equatable, Sendable {
        case notAllowed
        case gone
    }

    public static func allowed(_ app: TaskApp, selfIDs: Set<String>) -> Bool {
        let bytes = app.bundleID.utf8
        guard app.isRegular, (1...255).contains(bytes.count) else { return false }
        guard bytes.allSatisfy({ AppChannelCodec.isBundleByte($0) }) else { return false }
        return !selfIDs.contains(app.bundleID) && app.bundleID != placeholderID
    }

    public static func capture(_ frontmost: TaskApp?, selfIDs: Set<String>) -> TaskApp? {
        guard let frontmost, allowed(frontmost, selfIDs: selfIDs) else { return nil }
        return frontmost
    }

    public static func choices(_ running: [TaskApp], selfIDs: Set<String>) -> [TaskApp] {
        let ok = running.filter { allowed($0, selfIDs: selfIDs) }
        let sorted = ok.sorted {
            AppText.sanitise($0.name).localizedLowercase < AppText.sanitise($1.name).localizedLowercase
        }
        return Array(sorted.prefix(maxChoices))
    }

    /// The submit-time check: nil when the app may be the target now.
    public static func refusal(_ app: TaskApp?, selfIDs: Set<String>, workspace: TaskWorkspace) -> Refusal? {
        guard let app, allowed(app, selfIDs: selfIDs) else { return .notAllowed }
        return workspace.isRunning(app) ? nil : .gone
    }
}
