import AppKit
import Darwin
import Foundation
import Security

/// F049 (Rev 2 V8, Rev 3 W2, ADR 0033): which app a `launch` act may open, and whether it is running.
///
/// - **Location:** `urlForApplication(withBundleIdentifier:)` can resolve to a same-bundle copy anywhere
///   (e.g. ~/Downloads). F191 (D16, L35, ADR 0061): the path must pass `AppLocation`, the catalog's own rule:
///   under `/Applications/`, `/System/Applications/`, `/System/Library/CoreServices/` or the current user's
///   `~/Applications/` (`UserHome`, from the password database), at most one nested folder, no symlink
///   anywhere (the unresolved path must equal the resolved one) except Apple's Safari cryptex link. An app
///   deeper than one folder or reached through any other link no longer opens (intended narrowing).
/// - **Signature:** `SecStaticCodeCheckValidity` with `kSecCSBasicValidateOnly` (no resource or executable
///   page hashing, so Chrome checks in milliseconds, not seconds) against the requirement
///   `identifier "<bundle id>" and anchor apple generic` (Apple, App Store and Developer ID; never ad hoc).
///   The kernel and Gatekeeper still check the executable that actually runs.
/// - **Running:** from the kernel (`proc_listallpids` + `proc_pidpath` inside `Contents/MacOS/`), never
///   NSWorkspace's running list, which goes stale without an AppKit run loop (F069: hc-client runs one when
///   its overlay is on, but this read stays on the kernel either way, ADR 0049).
/// - **Open:** `NSWorkspace.openApplication(at:configuration:)` with `activates = true` and
///   `addsToRecentItems = false`. music-fixes (human 2026-12-22) reverses ADR 0033's `activates = false`: a
///   user who says "open Music" expects to see Music, so the launched (or already running) app comes to the
///   front. The act itself is gated like any launch (brain launch rules + the focus-change toggle).
///   https://developer.apple.com/documentation/appkit/nsworkspace/openconfiguration/activates
/// Compiled and type-checked; never called by tests (G2: built only in ClientApp).
public enum LaunchTrust {
    public static func roots(home: String?) -> [String] { AppLocation.roots(home: home) }

    /// The path rule alone (pure; tested): the catalog's D6 rule.
    public static func allowedLocation(_ path: String, home: String?) -> Bool {
        AppLocation.allowed(path, home: home)
    }

    /// The pure location decision (F191 Rev 1 R1): `resolved` iff the path has no symlink anywhere and passes
    /// the D6 rule, or it is Apple's cryptex link. `linkOwner` is the lstat owner of the unresolved entry when it
    /// is a symlink, else nil.
    public static func trustedPath(unresolved: String, resolved: String, home: String?, linkOwner: uid_t?)
        -> String?
    {
        if unresolved == resolved, allowedLocation(resolved, home: home) { return resolved }
        return AppLocation.appleLink(unresolved: unresolved, resolved: resolved, linkOwner: linkOwner)
            ? resolved : nil
    }

    public static func trustedURL(bundleID: String) -> URL? {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else {
            return nil
        }
        let unresolved = url.standardizedFileURL.path
        guard let resolved = RealDirectoryLister.realPath(unresolved) else { return nil }
        guard
            let path = trustedPath(
                unresolved: unresolved, resolved: resolved, home: UserHome.current(),
                linkOwner: linkOwner(unresolved))
        else { return nil }
        let trusted = URL(fileURLWithPath: path)
        return signed(trusted, bundleID: bundleID) ? trusted : nil
    }

    /// The entry's own owner when it is a symlink (lstat), else nil.
    static func linkOwner(_ path: String) -> uid_t? {
        var info = stat()
        guard lstat(path, &info) == 0, (info.st_mode & S_IFMT) == S_IFLNK else { return nil }
        return info.st_uid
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
        configuration.activates = true
        configuration.addsToRecentItems = false
        NSWorkspace.shared.openApplication(at: url, configuration: configuration) { _, _ in }
        return true
    }
}
