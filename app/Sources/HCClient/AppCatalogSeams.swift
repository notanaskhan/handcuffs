import Foundation

/// F191 D5: the catalog's three seams. The builder (`AppCatalogBuilder`) makes every decision; tests drive it
/// with fakes; the real implementations (`AppCatalogReal.swift`) are compiled and built only by the client
/// wiring and the batch B check tool, never called by tests (the G2 pattern).

/// One directory entry as `lstat` sees it (a symlink is never followed).
public struct DirectoryEntry: Sendable, Equatable {
    public var name: String
    public var isDirectory: Bool
    public var isSymlink: Bool
    /// A leading `.` or the `UF_HIDDEN` flag.
    public var isHidden: Bool
    /// Any package (`URLResourceKey.isPackageKey`), `.app` or not.
    public var isPackage: Bool
    /// The link's own owner (lstat), links only.
    public var linkOwnerUID: UInt32?
    /// The fully resolved path (realpath), links only.
    public var resolvedPath: String?

    public init(
        name: String, isDirectory: Bool, isSymlink: Bool, isHidden: Bool, isPackage: Bool,
        linkOwnerUID: UInt32? = nil, resolvedPath: String? = nil
    ) {
        self.name = name
        self.isDirectory = isDirectory
        self.isSymlink = isSymlink
        self.isHidden = isHidden
        self.isPackage = isPackage
        self.linkOwnerUID = linkOwnerUID
        self.resolvedPath = resolvedPath
    }
}

public struct DirectoryListing: Sendable, Equatable {
    public var entries: [DirectoryEntry]
    /// More entries existed than the limit let the lister read.
    public var truncated: Bool

    public init(entries: [DirectoryEntry], truncated: Bool) {
        self.entries = entries
        self.truncated = truncated
    }
}

public protocol DirectoryLister: Sendable {
    /// At most `limit` entries of the folder `path` (ending in `/`), or nil when it can't be read.
    func list(_ path: String, limit: Int) -> DirectoryListing?
    /// The folder's fully resolved path (no trailing `/`), or nil.
    func resolved(_ path: String) -> String?
    /// The folder's modification time in ns (the cache key, D10), or nil.
    func modifiedNs(_ path: String) -> Int64?
}

/// What reading `Contents/Info.plist` gave (Rev 1 R10).
public enum PlistRead: Sendable, Equatable {
    case missing
    /// `Info.plist` is a symlink (`O_NOFOLLOW`).
    case link
    /// Not a regular file (a FIFO, a folder…).
    case notRegular
    /// At most `limit + 1` bytes: more than `limit` is too big.
    case data(Data)
}

public protocol BundleReader: Sendable {
    /// `<bundle>/Contents` is a real directory (lstat: not a link).
    func contentsIsDirectory(_ bundle: String) -> Bool
    func infoPlist(_ bundle: String, limit: Int) -> PlistRead
    /// A regular file, not a link (lstat).
    func isRegularFile(_ path: String) -> Bool
    /// `FileManager.displayName(atPath:)`: the path itself when there is no file or an error occurs.
    func displayName(_ path: String) -> String
}

public enum RunningPolicy: Sendable, Equatable {
    case regular, accessory, prohibited
}

public struct RunningEntry: Sendable, Equatable {
    public var pid: Int32
    public var bundleID: String?
    public var name: String?
    public var policy: RunningPolicy
    public var terminated: Bool

    public init(pid: Int32, bundleID: String?, name: String?, policy: RunningPolicy, terminated: Bool) {
        self.pid = pid
        self.bundleID = bundleID
        self.name = name
        self.policy = policy
        self.terminated = terminated
    }
}

public protocol RunningAppSource: Sendable {
    func running() -> [RunningEntry]
}

/// A real app bundle's identity (D7).
public struct BundleInfo: Sendable, Equatable {
    public var bundleID: String
    public var name: String?
}

/// D7: what a real app bundle is. `Contents` a real directory; `Info.plist` a regular file of at most 1 MiB
/// that parses (PropertyListSerialization, never `Bundle(url:)`, which caches per URL) to a dictionary with a
/// `CFBundleIdentifier` passing the wire pattern and a `CFBundleExecutable` with no `/` whose
/// `Contents/MacOS/<exe>` is a regular file. The name is the display name, nil when the reader gave the path
/// back; cut to 128 scalars. Anything else is skipped (nil).
public enum BundleCheck {
    public static let plistLimit = 1 << 20

    public static func info(_ bundle: String, reader: BundleReader) -> BundleInfo? {
        guard reader.contentsIsDirectory(bundle) else { return nil }
        guard case .data(let data) = reader.infoPlist(bundle, limit: plistLimit), data.count <= plistLimit,
            let plist = try? PropertyListSerialization.propertyList(from: data, options: [], format: nil),
            let dict = plist as? [String: Any],
            let id = dict["CFBundleIdentifier"] as? String, PrivateLatch.isBundleID(id),
            let exe = dict["CFBundleExecutable"] as? String, !exe.isEmpty, !exe.contains("/"),
            exe != ".", exe != "..",
            reader.isRegularFile(bundle + "/Contents/MacOS/" + exe)
        else { return nil }
        return BundleInfo(bundleID: id, name: displayName(bundle, reader: reader))
    }

    static func displayName(_ bundle: String, reader: BundleReader) -> String? {
        let name = reader.displayName(bundle)
        return name == bundle ? nil : AppCatalogBuilder.cut(name)
    }
}
