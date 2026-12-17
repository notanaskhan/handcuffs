import Darwin
import Foundation

/// `snap --out PATH`: a new relative path under the current directory (no leading `/`, no `~`, no `..`,
/// no NUL, not `.`), created with O_CREAT|O_EXCL, mode 0600, and **no symlink anywhere in the path**.
///
/// O_NOFOLLOW_ANY (macOS 11+, in the 15.5 SDK's sys/fcntl.h): open(2) "do not follow symlinks in the
/// entire path"; if any component is a symbolic link the open fails with ELOOP. Checked 2026-12-17 with
/// `man 2 open` on this Mac. It covers the last component too; combined with O_NOFOLLOW the open fails
/// with EINVAL (measured 2026-12-17), so O_NOFOLLOW is not passed.
enum OutPath {
    static func isAllowed(_ path: String) -> Bool {
        guard !path.isEmpty, !path.hasPrefix("/"), !path.hasPrefix("~"), !path.contains("\0") else {
            return false
        }
        let parts = path.split(separator: "/", omittingEmptySubsequences: true)
        guard !parts.contains(".."), parts.last.map({ $0 != "." }) ?? false else { return false }
        return true
    }

    /// Opens `path` relative to `directory` (the current directory by default) for writing; nil when the
    /// text rule refuses it or the open fails (exists, symlink in the path, missing directory).
    static func create(_ path: String, in directory: Int32 = AT_FDCWD) -> Int32? {
        guard isAllowed(path) else { return nil }
        let flags = O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW_ANY | O_CLOEXEC
        let fd = openat(directory, path, flags, 0o600)
        return fd >= 0 ? fd : nil
    }
}
