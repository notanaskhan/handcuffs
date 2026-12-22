/// F049 / launch-live: is some process running the app at `bundle`? Read from the kernel's pid list and
/// executable paths, never NSWorkspace's running list (ADR 0049).
///
/// - A process whose executable lies inside `<bundle>/Contents/MacOS/` counts (as before).
/// - launch-live (human's Mac 2026-12-22): Google Chrome runs its main executable from a code-sign clone under
///   the per-user temp folder (`…/com.google.Chrome.code_sign_clone/…/Google Chrome.app.bundle/Contents/MacOS/
///   Google Chrome`), so a running Chrome was never seen and every "open Chrome" timed out. A process outside
///   the bundle counts only when its executable is the bundle's own executable name directly inside some
///   `Contents/MacOS/` folder (`isCandidate`) AND its running code passes `signedAs` (production: the kernel's
///   dynamic code identity for that pid against the bundle's identifier, Apple anchor and the trusted
///   bundle's own Team ID; `LaunchTrust.signedAs`). Helpers and look-alikes with other names are never asked.
///
/// What it decides: only whether a launch already has its app (skip the wait). The open itself always goes
/// to the trusted bundle URL, gated as before.
public struct RunningCheck: Sendable {
    public var pids: @Sendable () -> [Int32]
    public var path: @Sendable (Int32) -> String?
    public var signedAs: @Sendable (Int32) -> Bool

    public init(
        pids: @escaping @Sendable () -> [Int32], path: @escaping @Sendable (Int32) -> String?,
        signedAs: @escaping @Sendable (Int32) -> Bool
    ) {
        self.pids = pids
        self.path = path
        self.signedAs = signedAs
    }

    /// `bundle` is the trusted bundle path (no trailing slash); `executable` its `CFBundleExecutable`.
    public func isRunning(bundle: String, executable: String?) -> Bool {
        let inside = bundle + "/Contents/MacOS/"
        var candidates: [Int32] = []
        for pid in pids() where pid > 0 {
            guard let path = path(pid) else { continue }
            if path.hasPrefix(inside) { return true }
            if let executable, Self.isCandidate(path, executable: executable) { candidates.append(pid) }
        }
        return candidates.contains { signedAs($0) }
    }

    /// The path ends in `/Contents/MacOS/<executable>` (a non-empty name with no slash).
    public static func isCandidate(_ path: String, executable: String) -> Bool {
        guard !executable.isEmpty, !executable.contains("/") else { return false }
        return path.hasSuffix("/Contents/MacOS/" + executable)
    }
}
