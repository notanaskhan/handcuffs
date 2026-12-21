import Foundation
import HCClient

/// F191 fakes for the catalog seams: an in-memory folder tree, bundle files and running apps. Nothing here
/// touches the real filesystem or NSWorkspace; call counts prove a refused request listed nothing.
final class FakeLister: DirectoryLister, @unchecked Sendable {
    private let lock = NSLock()
    /// folder path (with trailing slash) → entries
    var folders: [String: [DirectoryEntry]] = [:]
    /// a folder path (no trailing slash) → its resolved path, when it differs (a symlinked root)
    var links: [String: String] = [:]
    var modified: [String: Int64] = [:]
    var block: (@Sendable () -> Void)?
    private(set) var listed: [String] = []
    var calls: Int { lock.withLock { listed.count + resolves } }
    private var resolves = 0

    func list(_ path: String, limit: Int) -> DirectoryListing? {
        block?()
        lock.withLock { listed.append(path) }
        guard let entries = folders[path] else { return nil }
        return DirectoryListing(entries: Array(entries.prefix(limit)), truncated: entries.count > limit)
    }

    func resolved(_ path: String) -> String? {
        lock.withLock { resolves += 1 }
        return links[path] ?? path
    }

    func modifiedNs(_ path: String) -> Int64? { modified[path] ?? 1 }

    /// Adds a bundle folder `name` (or any entry) under `folder`.
    func add(_ folder: String, _ entry: DirectoryEntry) {
        folders[folder, default: []].append(entry)
    }
}

extension DirectoryEntry {
    static func dir(_ name: String, hidden: Bool = false, package: Bool = false) -> DirectoryEntry {
        DirectoryEntry(name: name, isDirectory: true, isSymlink: false, isHidden: hidden, isPackage: package)
    }

    static func link(_ name: String, to resolved: String, owner: UInt32 = 0) -> DirectoryEntry {
        DirectoryEntry(
            name: name, isDirectory: false, isSymlink: true, isHidden: false, isPackage: false,
            linkOwnerUID: owner, resolvedPath: resolved)
    }

    static func file(_ name: String) -> DirectoryEntry {
        DirectoryEntry(name: name, isDirectory: false, isSymlink: false, isHidden: false, isPackage: false)
    }
}

/// One fake bundle's files: the Info.plist bytes (or what reading it gives), the executable, Contents' kind.
struct FakeBundle: Sendable {
    var plist: PlistRead
    var executableRegular = true
    var contentsIsDirectory = true
    var displayName: String?

    static func app(_ id: String, name: String? = nil, executable: String = "App") -> FakeBundle {
        let dict: [String: Any] = ["CFBundleIdentifier": id, "CFBundleExecutable": executable]
        let data = try! PropertyListSerialization.data(fromPropertyList: dict, format: .xml, options: 0)
        return FakeBundle(plist: .data(data), displayName: name)
    }

    static func plist(_ dict: [String: Any]) -> FakeBundle {
        let data = try! PropertyListSerialization.data(fromPropertyList: dict, format: .xml, options: 0)
        return FakeBundle(plist: .data(data), displayName: "X")
    }
}

final class FakeBundleReader: BundleReader, @unchecked Sendable {
    private let lock = NSLock()
    var bundles: [String: FakeBundle] = [:]
    private(set) var reads = 0

    func contentsIsDirectory(_ bundle: String) -> Bool {
        lock.withLock { reads += 1 }
        return bundles[bundle]?.contentsIsDirectory ?? false
    }

    func infoPlist(_ bundle: String, limit: Int) -> PlistRead {
        lock.withLock { reads += 1 }
        guard let plist = bundles[bundle]?.plist else { return .missing }
        if case .data(let data) = plist { return .data(data.prefix(limit + 1)) }
        return plist
    }

    func isRegularFile(_ path: String) -> Bool {
        guard let range = path.range(of: ".app/Contents/MacOS/") else { return false }
        let bundle = String(path[..<range.lowerBound]) + ".app"
        return bundles[bundle]?.executableRegular ?? false
    }

    func displayName(_ path: String) -> String {
        bundles[path]?.displayName ?? path
    }
}

final class FakeRunningApps: RunningAppSource, @unchecked Sendable {
    var apps: [RunningEntry] = []
    private(set) var calls = 0

    func running() -> [RunningEntry] {
        calls += 1
        return apps
    }

    static func regular(_ pid: Int32, _ id: String, _ name: String? = nil) -> RunningEntry {
        RunningEntry(pid: pid, bundleID: id, name: name, policy: .regular, terminated: false)
    }
}

/// A fake Mac: home `/Users/me`, the four roots present (empty) unless a test fills them.
struct CatalogScene {
    let lister = FakeLister()
    let reader = FakeBundleReader()
    let running = FakeRunningApps()
    var home: String? = "/Users/me"

    init() {
        for root in [
            "/Applications/", "/System/Applications/", "/System/Library/CoreServices/",
            "/Users/me/Applications/",
        ] {
            lister.folders[root] = []
        }
    }

    /// A real bundle at `folder + name` with `id`.
    func bundle(_ folder: String, _ name: String, _ id: String, display: String? = nil) {
        lister.add(folder, .dir(name))
        reader.bundles[folder + name] = .app(id, name: display ?? String(name.dropLast(4)))
    }

    func builder() -> AppCatalogBuilder {
        AppCatalogBuilder(lister: lister, reader: reader, running: running, home: home)
    }

    func build() -> AppCatalogBuilder.Result { builder().build() }
}
