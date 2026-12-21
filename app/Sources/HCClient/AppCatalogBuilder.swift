import Foundation
import HCProtocol

/// F191 D6, D9, D10 (docs/sprints/F191.md, ADR 0061): the app catalog, all decisions here, I/O only through the
/// three seams (fakes in tests).
///
/// - Installed: each root (`AppLocation.roots`, current user's home only) whose own resolved path is itself,
///   then `<root><X>.app` and `<root><F>/<X>.app` (never deeper), real directories only: no symlink except
///   Apple's Safari cryptex link (`AppLocation.appleLink`), no hidden entry, no package or `.app` used as a
///   folder. Every candidate passes `AppLocation.allowed` too (the rule LaunchTrust uses) and `BundleCheck`.
/// - Bounds: at most `maxPerDirectory` entries read per folder and `maxTotal` per listing; hitting either sets
///   `truncated` (a hostile ~/Applications can't make a listing unbounded).
/// - Running: regular, live apps with a valid bundle id; instances of one bundle id merge (pids ascending,
///   the lowest 16 kept); an installed app's entry takes its pids and keeps its installed name.
/// - Name precedence: the first installed bundle in root order (top level, then nested folders, each by byte
///   order of the file name), else the running app's name; cut to 128 scalars, empty → nil.
/// - Order and cap: by bundle id (UTF-8 bytes); the first `maxEntries`, `truncated` if more existed.
/// - Cache (D10): the installed part is reused while every folder read last time has the same modification
///   time; any change or unreadable date rescans. The running part is never cached. Use from one queue only.
public final class AppCatalogBuilder: @unchecked Sendable {
    public static let maxEntries = 2000
    public static let maxPerDirectory = 4096
    public static let maxTotal = 20000
    public static let maxPids = 16

    public struct Result: Sendable, Equatable {
        public var entries: [CatalogEntry]
        public var truncated: Bool
        /// Directory entries read for the installed part (cached or fresh).
        public var scanned: Int
    }

    struct Installed {
        var apps: [String: String?] = [:]  // bundle id → name (first in precedence order)
        var truncated = false
        var scanned = 0
        var folders: [String: Int64] = [:]  // every folder read → its modification time
    }

    private let lister: DirectoryLister
    private let reader: BundleReader
    private let running: RunningAppSource
    private let roots: [String]
    private let home: String?
    private var cache: Installed?

    public init(lister: DirectoryLister, reader: BundleReader, running: RunningAppSource, home: String?) {
        self.lister = lister
        self.reader = reader
        self.running = running
        self.roots = AppLocation.roots(home: home)
        self.home = home
    }

    public func build() -> Result {
        let installed = cachedInstalled() ?? scanInstalled()
        cache = installed
        var merged: [String: (name: String?, pids: [Int64], installed: Bool)] = [:]
        for (id, name) in installed.apps { merged[id] = (name, [], true) }
        for app in running.running() where Self.listable(app) {
            guard let id = app.bundleID else { continue }
            var entry = merged[id] ?? (app.name.flatMap(Self.cut), [], false)
            entry.pids.append(Int64(app.pid))
            merged[id] = entry
        }
        let sorted = merged.keys.sorted { Array($0.utf8).lexicographicallyPrecedes(Array($1.utf8)) }
        let entries = sorted.prefix(Self.maxEntries).map { id -> CatalogEntry in
            let entry = merged[id]!
            let pids = Array(Set(entry.pids).sorted().prefix(Self.maxPids))
            return CatalogEntry(bundleId: id, name: entry.name, pids: pids, installed: entry.installed)
        }
        return Result(
            entries: entries, truncated: installed.truncated || sorted.count > Self.maxEntries,
            scanned: installed.scanned)
    }

    static func listable(_ app: RunningEntry) -> Bool {
        guard !app.terminated, app.policy == .regular, app.pid > 0, let id = app.bundleID else {
            return false
        }
        return PrivateLatch.isBundleID(id)
    }

    /// At most 128 Unicode scalars (the wire counts code points); empty → nil.
    static func cut(_ text: String) -> String? {
        var scalars = String.UnicodeScalarView()
        scalars.append(contentsOf: text.unicodeScalars.prefix(CatalogEntry.nameMax))
        let name = String(scalars)
        return name.isEmpty ? nil : name
    }

    private func cachedInstalled() -> Installed? {
        guard let cache, !cache.folders.isEmpty else { return nil }
        for (folder, time) in cache.folders where (lister.modifiedNs(folder) ?? Self.absent) != time {
            return nil
        }
        return cache
    }

    /// A folder that couldn't be dated (missing): unchanged while it stays missing.
    static let absent: Int64 = -1

    private func scanInstalled() -> Installed {
        var state = Installed()
        for root in roots {
            state.folders[root] = lister.modifiedNs(root) ?? Self.absent  // a root that appears later rescans
            guard lister.resolved(String(root.dropLast())) == String(root.dropLast()) else { continue }
            var nested: [String] = []
            for entry in read(root, &state) {
                if entry.name.hasSuffix(".app") {
                    add(root, entry, &state)
                } else if entry.isDirectory, !entry.isSymlink, !entry.isPackage {
                    nested.append(root + entry.name + "/")
                }
            }
            for folder in nested {
                for entry in read(folder, &state) where entry.name.hasSuffix(".app") {
                    add(folder, entry, &state)
                }
            }
        }
        return state
    }

    /// One folder's visible entries, sorted by byte order, within the bounds.
    private func read(_ folder: String, _ state: inout Installed) -> [DirectoryEntry] {
        let left = Self.maxTotal - state.scanned
        guard left > 0 else {
            state.truncated = true
            return []
        }
        state.folders[folder] = lister.modifiedNs(folder) ?? Self.absent
        guard let listing = lister.list(folder, limit: min(Self.maxPerDirectory, left)) else { return [] }
        state.scanned += listing.entries.count
        state.truncated = state.truncated || listing.truncated
        return listing.entries.filter { !$0.isHidden && !$0.name.hasPrefix(".") }
            .sorted { Array($0.name.utf8).lexicographicallyPrecedes(Array($1.name.utf8)) }
    }

    /// One `.app` entry: a real bundle directory, or Apple's cryptex link; first name wins.
    private func add(_ folder: String, _ entry: DirectoryEntry, _ state: inout Installed) {
        let path = folder + entry.name
        let info: BundleInfo?
        if entry.isSymlink {
            guard let resolved = entry.resolvedPath,
                AppLocation.appleLink(unresolved: path, resolved: resolved, linkOwner: entry.linkOwnerUID)
            else { return }
            info = BundleCheck.info(resolved, reader: reader).map {
                BundleInfo(bundleID: $0.bundleID, name: BundleCheck.displayName(path, reader: reader))
            }
        } else {
            guard entry.isDirectory, AppLocation.allowed(path, home: home) else { return }
            info = BundleCheck.info(path, reader: reader)
        }
        guard let info, state.apps[info.bundleID] == nil else { return }
        state.apps[info.bundleID] = .some(info.name)
    }
}
