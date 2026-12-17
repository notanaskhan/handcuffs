import AppKit
import Darwin
import Foundation
import Security

/// F049 (Rev 2 V8, Rev 3 W2, ADR 0033): which app a `launch` act may open, and whether it is running.
///
/// - **Location:** `urlForApplication(withBundleIdentifier:)` can resolve to a same-bundle copy anywhere
///   (e.g. ~/Downloads). The resolved, symlink-free path must sit under `/Applications/`,
///   `/System/Applications/` or `/System/Library/CoreServices/`. `~/Applications` is not allowed.
/// - **Signature:** `SecStaticCodeCheckValidity` with `kSecCSBasicValidateOnly` (no resource or executable
///   page hashing, so Chrome checks in milliseconds, not seconds) against the requirement
///   `identifier "<bundle id>" and anchor apple generic` (Apple, App Store and Developer ID; never ad hoc).
///   The kernel and Gatekeeper still check the executable that actually runs.
/// - **Running:** from the kernel (`proc_listallpids` + `proc_pidpath` inside `Contents/MacOS/`), never
///   NSWorkspace's running list, which goes stale without an AppKit run loop.
/// - **Open:** `NSWorkspace.openApplication(at:configuration:)` with `activates = false` and
///   `addsToRecentItems = false`. An app may still activate itself when it starts (ADR 0033).
/// Compiled and type-checked; never called by tests (G2: built only in ClientApp).
public enum LaunchTrust {
    public static let roots = ["/Applications/", "/System/Applications/", "/System/Library/CoreServices/"]

    /// The path rule alone (pure; tested).
    public static func allowedLocation(_ path: String) -> Bool {
        roots.contains { path.hasPrefix($0) } && path.hasSuffix(".app") && !path.contains("/../")
    }

    public static func trustedURL(bundleID: String) -> URL? {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else {
            return nil
        }
        let resolved = url.resolvingSymlinksInPath().standardizedFileURL
        #if HC_LIVE_HARNESS
            // F049 Rev 3 W1 (c): the FixtureApp-only harness build (never a shipped product) may launch the
            // ad-hoc signed fixture from its own build folder.
            if let root = ProcessInfo.processInfo.environment["HC_LAUNCH_TEST_ROOT"], !root.isEmpty,
                resolved.path.hasPrefix(root)
            {
                return resolved
            }
        #endif
        guard allowedLocation(resolved.path) else { return nil }
        return signed(resolved, bundleID: bundleID) ? resolved : nil
    }

    static func signed(_ url: URL, bundleID: String) -> Bool {
        guard PrivateLatch.isBundleID(bundleID) else { return false }
        var code: SecStaticCode?
        guard SecStaticCodeCreateWithPath(url as CFURL, [], &code) == errSecSuccess, let code else {
            return false
        }
        var requirement: SecRequirement?
        let text = "identifier \"\(bundleID)\" and anchor apple generic" as CFString
        guard SecRequirementCreateWithString(text, [], &requirement) == errSecSuccess, let requirement else {
            return false
        }
        let flags = SecCSFlags(rawValue: kSecCSBasicValidateOnly)
        return SecStaticCodeCheckValidity(code, flags, requirement) == errSecSuccess
    }

    /// Some process's executable lies inside `<bundle>/Contents/MacOS/`.
    public static func isRunning(_ bundle: URL) -> Bool {
        let prefix = bundle.appendingPathComponent("Contents/MacOS/").path
        let count = proc_listallpids(nil, 0)
        guard count > 0 else { return false }
        var pids = [pid_t](repeating: 0, count: Int(count) + 32)
        let filled = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.size))
        guard filled > 0 else { return false }
        var buffer = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN))
        for pid in pids.prefix(Int(filled)) where pid > 0 {
            let length = proc_pidpath(pid, &buffer, UInt32(buffer.count))
            guard length > 0 else { continue }
            let path = String(
                decoding: buffer.prefix(Int(length)).map { UInt8(bitPattern: $0) }, as: UTF8.self)
            if path.hasPrefix(prefix) { return true }
        }
        return false
    }

    public static func open(_ url: URL) -> Bool {
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = false
        configuration.addsToRecentItems = false
        NSWorkspace.shared.openApplication(at: url, configuration: configuration) { _, _ in }
        return true
    }
}
