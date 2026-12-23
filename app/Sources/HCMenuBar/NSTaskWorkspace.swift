import AppKit
import HCAppCore

/// F180 (Rev 2 R10): the task bar's read-only view of the running apps, from NSWorkspace. It never activates,
/// launches or hides anything.
final class NSTaskWorkspace: TaskWorkspace {
    func frontmost() -> TaskApp? { NSWorkspace.shared.frontmostApplication.map(Self.app) }

    func running() -> [TaskApp] {
        NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular }.map(Self.app)
    }

    func isRunning(_ app: TaskApp) -> Bool {
        guard let running = NSRunningApplication(processIdentifier: app.pid) else { return false }
        return !running.isTerminated && running.bundleIdentifier == app.bundleID
    }

    static func app(_ running: NSRunningApplication) -> TaskApp {
        TaskApp(
            pid: running.processIdentifier, bundleID: running.bundleIdentifier ?? "",
            name: running.localizedName ?? running.bundleIdentifier ?? "?",
            isRegular: running.activationPolicy == .regular)
    }
}

/// F180 (G-T3): the app's stored settings: the task bar shortcut (`Hotkey.defaultsKey`) and, F154 (G-S3), the
/// saved setup choice (`SetupStore.key`: provider, typed name and address; never a key) and onboarding's
/// progress (`OnboardingProgress.defaultsKey`: step, skips, asked permissions). The only file in the
/// app that touches UserDefaults; it refuses every other key.
final class AppSettings: SettingsStore {
    private let defaults = UserDefaults.standard

    func string(forKey key: String) -> String? {
        allowed(key) ? defaults.string(forKey: key) : nil
    }

    func set(_ value: String, forKey key: String) {
        guard allowed(key) else { return }
        defaults.set(value, forKey: key)
    }

    private func allowed(_ key: String) -> Bool {
        key == Hotkey.defaultsKey || key == SetupStore.key || key == OnboardingProgress.defaultsKey
    }

    /// Graphite: the built-in agent's display name, read only (set with `defaults write`; never written here).
    var agentDisplayName: String? { defaults.string(forKey: AgentName.defaultsKey) }
}
