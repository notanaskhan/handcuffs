import Foundation

/// `snap --out PATH`: a new relative path under the current directory (no leading `/`, no `~`, no `..`,
/// no NUL, not `.`). The file is then opened with O_CREAT|O_EXCL|O_NOFOLLOW, mode 0600.
enum OutPath {
    static func isAllowed(_ path: String) -> Bool {
        guard !path.isEmpty, !path.hasPrefix("/"), !path.hasPrefix("~"), !path.contains("\0") else {
            return false
        }
        let parts = path.split(separator: "/", omittingEmptySubsequences: true)
        guard !parts.contains(".."), parts.last.map({ $0 != "." }) ?? false else { return false }
        return true
    }
}
