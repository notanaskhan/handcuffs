import AppKit
import Darwin
import Foundation

/// F191: the real catalog seams. Compiled and type-checked; built only by `AppCatalogBuilder.live` (the client
/// wiring and the batch B check tool), never called by tests (the G2 pattern). Read-only: nothing here
/// launches, activates or writes anything.
///
/// Apple docs (checked 2026-12-21, docs/sprints/F191.md § 12): `FileManager.enumerator(at:includingPropertiesForKeys:
/// options:errorHandler:)` with `.skipsSubdirectoryDescendants` is lazy, so a folder is read only up to the
/// limit; `URLResourceKey.isSymbolicLinkKey`, `.isHiddenKey` (UF_HIDDEN), `.isPackageKey`, `.isDirectoryKey`;
/// `FileManager.displayName(atPath:)` returns the path as is on error; `NSRunningApplication(processIdentifier:)`
/// is nil when no app has that pid and thread-safe; pids come from the kernel (`proc_listallpids`, ADR 0049),
/// never `NSWorkspace.runningApplications` (it only updates while the main run loop runs in a common mode).
struct RealDirectoryLister: DirectoryLister {
    static let keys: [URLResourceKey] = [.isDirectoryKey, .isSymbolicLinkKey, .isHiddenKey, .isPackageKey]

    func list(_ path: String, limit: Int) -> DirectoryListing? {
        let folder = URL(fileURLWithPath: path, isDirectory: true)
        guard
            let walker = FileManager.default.enumerator(
                at: folder, includingPropertiesForKeys: Self.keys, options: [.skipsSubdirectoryDescendants],
                errorHandler: { _, _ in true })
        else { return nil }
        var entries: [DirectoryEntry] = []
        for case let url as URL in walker {
            if entries.count == limit { return DirectoryListing(entries: entries, truncated: true) }
            guard let values = try? url.resourceValues(forKeys: Set(Self.keys)) else { continue }
            let link = values.isSymbolicLink == true
            let full = path + url.lastPathComponent
            entries.append(
                DirectoryEntry(
                    name: url.lastPathComponent, isDirectory: values.isDirectory == true, isSymlink: link,
                    isHidden: values.isHidden == true, isPackage: values.isPackage == true,
                    linkOwnerUID: link ? Self.owner(full) : nil,
                    resolvedPath: link ? Self.realPath(full) : nil))
        }
        return DirectoryListing(entries: entries, truncated: false)
    }

    func resolved(_ path: String) -> String? { Self.realPath(path) }

    func modifiedNs(_ path: String) -> Int64? {
        var info = stat()
        guard lstat(path, &info) == 0 else { return nil }
        return Int64(info.st_mtimespec.tv_sec) * 1_000_000_000 + Int64(info.st_mtimespec.tv_nsec)
    }

    static func owner(_ path: String) -> UInt32? {
        var info = stat()
        return lstat(path, &info) == 0 ? info.st_uid : nil
    }

    static func realPath(_ path: String) -> String? {
        guard let real = realpath(path, nil) else { return nil }
        defer { free(real) }
        return String(cString: real)
    }
}

/// Rev 1 R10: `Contents` must be a real directory (lstat); `Info.plist` is opened `O_NOFOLLOW | O_NONBLOCK`,
/// must be a regular file (fstat) and is read up to `limit + 1` bytes; the executable is checked with lstat.
struct RealBundleReader: BundleReader {
    func contentsIsDirectory(_ bundle: String) -> Bool {
        var info = stat()
        return lstat(bundle + "/Contents", &info) == 0 && (info.st_mode & S_IFMT) == S_IFDIR
    }

    func infoPlist(_ bundle: String, limit: Int) -> PlistRead {
        let fd = open(bundle + "/Contents/Info.plist", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
        guard fd >= 0 else { return errno == ELOOP ? .link : .missing }
        defer { close(fd) }
        var info = stat()
        guard fstat(fd, &info) == 0, (info.st_mode & S_IFMT) == S_IFREG else { return .notRegular }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 64 * 1024)
        while data.count <= limit {
            let count = read(fd, &buffer, min(buffer.count, limit + 1 - data.count))
            guard count > 0 else { break }
            data.append(contentsOf: buffer.prefix(count))
        }
        return .data(data)
    }

    func isRegularFile(_ path: String) -> Bool {
        var info = stat()
        return lstat(path, &info) == 0 && (info.st_mode & S_IFMT) == S_IFREG
    }

    func displayName(_ path: String) -> String { FileManager.default.displayName(atPath: path) }
}

/// D8: pids from the kernel, then a fresh `NSRunningApplication` per pid for policy, bundle id and name (the
/// freshness of a new instance is our inference from Apple's overview, Rev 1 R15; the kernel list is the
/// liveness source).
struct RealRunningApps: RunningAppSource {
    func running() -> [RunningEntry] {
        let count = proc_listallpids(nil, 0)
        guard count > 0 else { return [] }
        var pids = [pid_t](repeating: 0, count: Int(count) + 32)
        let filled = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.size))
        guard filled > 0 else { return [] }
        return pids.prefix(Int(filled)).compactMap { pid -> RunningEntry? in
            guard pid > 0, let app = NSRunningApplication(processIdentifier: pid) else { return nil }
            let policy: RunningPolicy =
                switch app.activationPolicy {
                case .regular: .regular
                case .accessory: .accessory
                default: .prohibited
                }
            return RunningEntry(
                pid: pid, bundleID: app.bundleIdentifier, name: app.localizedName, policy: policy,
                terminated: app.isTerminated)
        }
    }
}

extension AppCatalogBuilder {
    /// The real builder for the current user (the client wiring and `hc-apps-check` only).
    public static func live() -> AppCatalogBuilder {
        AppCatalogBuilder(
            lister: RealDirectoryLister(), reader: RealBundleReader(), running: RealRunningApps(),
            home: UserHome.current())
    }
}

extension AppCatalogBuilder {
    /// The real seams one by one, for `hc-apps-check` (batch B timing and the ~/Applications trust list).
    public static func realLister() -> DirectoryLister { RealDirectoryLister() }
    public static func realReader() -> BundleReader { RealBundleReader() }
    public static func realRunning() -> RunningAppSource { RealRunningApps() }
}
