import Darwin

/// F154 (docs/sprints/F154.md § 0.4 a, § 0.9): where routing.toml lives and the owned-file checks the reader and
/// the writer share, mirroring the brain's `hc.core.owned_file`: a folder or file is ours only when it is owned
/// by our uid, not group- or world-writable and has no extended ACL ("can't tell" counts as one). Every check
/// runs on an open descriptor (`fstat`, `acl_get_fd_np`), never on a path. Ancestors above the folder are not
/// checked (as in the brain).
public struct RoutingLocation: Sendable, Equatable {
    /// The Application Support folder (tests: a temp folder). Built only by ModelSetupWiring (G-S5).
    public let base: String
    public static let folderName = "handcuffs"
    public static let fileName = "routing.toml"

    public init(base: String) { self.base = base }
}

public struct FileFacts: Sendable, Equatable {
    public var mode: mode_t
    public var uid: uid_t
    public var size: Int64
}

/// The stat, uid and ACL calls the checks use; tests replace the answers (the brain's `FileAccess`).
public protocol SetupFiles: Sendable {
    func facts(_ fd: Int32) -> FileFacts?
    func currentUID() -> uid_t
    /// true: an ACL entry; false: none; nil: can't tell (refused).
    func hasACL(_ fd: Int32) -> Bool?
}

public struct RealSetupFiles: SetupFiles {
    public init() {}

    public func facts(_ fd: Int32) -> FileFacts? {
        var info = stat()
        guard fstat(fd, &info) == 0 else { return nil }
        return FileFacts(mode: info.st_mode, uid: info.st_uid, size: info.st_size)
    }

    public func currentUID() -> uid_t { getuid() }

    /// man acl_get_fd_np / acl_get_entry (macOS 27.2): NULL with ENOENT (or ENOTSUP/EOPNOTSUPP) means none;
    /// `acl_get_entry(…, ACL_FIRST_ENTRY, …)` is 0 with an entry, -1/EINVAL without; anything else: can't tell.
    public func hasACL(_ fd: Int32) -> Bool? {
        errno = 0
        guard let acl = acl_get_fd_np(fd, ACL_TYPE_EXTENDED) else {
            return [ENOENT, ENOTSUP, EOPNOTSUPP].contains(errno) ? false : nil
        }
        defer { acl_free(UnsafeMutableRawPointer(acl)) }
        var entry: acl_entry_t?
        errno = 0
        let result = acl_get_entry(acl, ACL_FIRST_ENTRY.rawValue, &entry)
        if result == 0 { return true }
        return result == -1 && errno == EINVAL ? false : nil
    }
}

public enum OwnedProblem: Sendable, Equatable {
    case notOwned
    case notPlainFile
    case tooLarge
    case unreadable
}

enum Owned {
    static let maxBytes: Int64 = 64 * 1024
    static let dirFlags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC
    static let readFlags = O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC

    /// nil when the descriptor's file is ours; `regular` also requires a regular file of at most 64 KiB.
    static func check(_ fd: Int32, _ files: SetupFiles, regular: Bool) -> OwnedProblem? {
        guard let facts = files.facts(fd) else { return .unreadable }
        let kind = facts.mode & S_IFMT
        if regular {
            guard kind == S_IFREG else { return .notPlainFile }
        } else {
            guard kind == S_IFDIR else { return .notOwned }
        }
        guard facts.uid == files.currentUID(), facts.mode & (S_IWGRP | S_IWOTH) == 0 else { return .notOwned }
        guard files.hasACL(fd) == false else { return .notOwned }
        if regular && facts.size > maxBytes { return .tooLarge }
        return nil
    }

    /// The checked folder's descriptor (the caller closes it), or nil when it is missing (`missing` true) or
    /// not ours.
    static func openFolder(_ location: RoutingLocation, _ files: SetupFiles) -> (fd: Int32?, missing: Bool) {
        let base = open(location.base, dirFlags)
        guard base >= 0 else { return (nil, errno == ENOENT) }
        defer { close(base) }
        let folder = openat(base, RoutingLocation.folderName, dirFlags)
        guard folder >= 0 else { return (nil, errno == ENOENT) }
        if check(folder, files, regular: false) != nil {
            close(folder)
            return (nil, false)
        }
        return (folder, false)
    }

    /// The bytes of routing.toml in the open folder: nil + nil when it doesn't exist.
    static func readFile(_ folder: Int32, _ files: SetupFiles) -> (bytes: [UInt8]?, problem: OwnedProblem?) {
        let fd = openat(folder, RoutingLocation.fileName, readFlags)
        guard fd >= 0 else {
            switch errno {
            case ENOENT: return (nil, nil)
            case ELOOP: return (nil, .notPlainFile)  // a symlink (O_NOFOLLOW)
            default: return (nil, .unreadable)
            }
        }
        defer { close(fd) }
        if let problem = check(fd, files, regular: true) { return (nil, problem) }
        var out: [UInt8] = []
        var chunk = [UInt8](repeating: 0, count: 16 * 1024)
        while true {
            let count = chunk.withUnsafeMutableBytes { read(fd, $0.baseAddress, $0.count) }
            if count < 0 { return (nil, .unreadable) }
            if count == 0 { break }
            out += chunk[0..<count]
            if Int64(out.count) > maxBytes { return (nil, .tooLarge) }  // grew after fstat
        }
        return (out, nil)
    }
}
