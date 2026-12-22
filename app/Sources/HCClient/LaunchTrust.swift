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
///   its overlay is on, but this read stays on the kernel either way, ADR 0049). launch-live: or a code-sign
///   clone of the bundle (Chrome) whose running code is signed as the trusted bundle (`RunningCheck`).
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

    /// launch-live: the app at `bundle` is running (`RunningCheck`: inside the bundle, or a code-sign clone of
    /// it whose running code is signed as the trusted bundle).
    public static func isRunning(_ bundle: URL, bundleID: String) -> Bool {
        let executable = Bundle(url: bundle)?.object(forInfoDictionaryKey: "CFBundleExecutable") as? String
        let team = teamID(bundle)
        let check = RunningCheck(
            pids: { kernelPIDs() }, path: { pidPath($0) },
            signedAs: { signedAs(pid: $0, bundleID: bundleID, team: team) })
        return check.isRunning(bundle: bundle.path, executable: executable)
    }

    static func kernelPIDs() -> [Int32] {
        let count = proc_listallpids(nil, 0)
        guard count > 0 else { return [] }
        var pids = [pid_t](repeating: 0, count: Int(count) + 32)
        let filled = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.size))
        guard filled > 0 else { return [] }
        return Array(pids.prefix(Int(filled)))
    }

    static func pidPath(_ pid: Int32) -> String? {
        var buffer = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN))
        let length = proc_pidpath(pid, &buffer, UInt32(buffer.count))
        guard length > 0 else { return nil }
        return String(decoding: buffer.prefix(Int(length)).map { UInt8(bitPattern: $0) }, as: UTF8.self)
    }

    /// The trusted bundle's signing Team ID (`kSecCodeInfoTeamIdentifier`), nil for Apple's own apps.
    static func teamID(_ bundle: URL) -> String? {
        var code: SecStaticCode?
        guard SecStaticCodeCreateWithPath(bundle as CFURL, [], &code) == errSecSuccess, let code else {
            return nil
        }
        var info: CFDictionary?
        let flags = SecCSFlags(rawValue: kSecCSSigningInformation)
        guard SecCodeCopySigningInformation(code, flags, &info) == errSecSuccess,
            let dict = info as? [String: Any]
        else { return nil }
        return dict[kSecCodeInfoTeamIdentifier as String] as? String
    }

    /// The requirement a code-sign clone's running code must meet: the bundle id, and the trusted bundle's
    /// own Team ID on a Developer ID / App Store leaf, or Apple's own anchor when it has none. Pure (tested).
    public static func cloneRequirement(bundleID: String, team: String?) -> String? {
        guard PrivateLatch.isBundleID(bundleID) else { return nil }
        guard let team else { return "identifier \"\(bundleID)\" and anchor apple" }
        guard !team.isEmpty, team.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber) }) else {
            return nil
        }
        return
            "identifier \"\(bundleID)\" and anchor apple generic and certificate leaf[subject.OU] = \"\(team)\""
    }

    /// The running code of `pid` (the kernel's view, `SecCodeCopyGuestWithAttributes` +
    /// `SecCodeCheckValidity`) meets `cloneRequirement`.
    /// https://developer.apple.com/documentation/security/seccodecopyguestwithattributes(_:_:_:_:)
    static func signedAs(pid: Int32, bundleID: String, team: String?) -> Bool {
        guard let text = cloneRequirement(bundleID: bundleID, team: team) else { return false }
        var code: SecCode?
        let attributes = [kSecGuestAttributePid: pid] as CFDictionary
        guard SecCodeCopyGuestWithAttributes(nil, attributes, [], &code) == errSecSuccess, let code else {
            return false
        }
        var requirement: SecRequirement?
        guard SecRequirementCreateWithString(text as CFString, [], &requirement) == errSecSuccess,
            let requirement
        else { return false }
        return SecCodeCheckValidity(code, [], requirement) == errSecSuccess
    }

    public static func open(_ url: URL) -> Bool {
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        configuration.addsToRecentItems = false
        NSWorkspace.shared.openApplication(at: url, configuration: configuration) { _, _ in }
        return true
    }
}
