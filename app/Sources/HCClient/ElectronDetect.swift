import Foundation

/// The one filesystem question Electron detection asks (F065). Read-only: nothing is opened, read, loaded
/// or run from the bundle.
public protocol BundleFS: Sendable {
    /// True when `path` exists and is a directory.
    func isDirectory(_ path: String) -> Bool
}

public struct RealBundleFS: BundleFS {
    public init() {}

    public func isDirectory(_ path: String) -> Bool {
        var directory: ObjCBool = false
        return FileManager.default.fileExists(atPath: path, isDirectory: &directory) && directory.boolValue
    }
}

/// Electron detection by bundle contents (contract "Detection"): an app built from Electron's prebuilt
/// `Electron.app` keeps `Contents/Frameworks/Electron Framework.framework`.
public enum ElectronDetect {
    public static let marker = "/Contents/Frameworks/Electron Framework.framework"
    public static let maxPathBytes = 1024

    /// Whether the bundle at `bundlePath` is an Electron app. An unusable path is "no" with no filesystem call.
    public static func isElectron(bundlePath: String?, fs: some BundleFS) -> Bool {
        guard let bundlePath, usable(bundlePath) else { return false }
        return fs.isDirectory(bundlePath + marker)
    }

    /// Absolute, ends in `.app`, no `..` component, at most 1024 UTF-8 bytes, no NUL.
    static func usable(_ path: String) -> Bool {
        guard path.hasPrefix("/"), path.hasSuffix(".app"), path.utf8.count <= maxPathBytes else {
            return false
        }
        guard !path.utf8.contains(0) else { return false }
        return !path.split(separator: "/", omittingEmptySubsequences: true).contains("..")
    }
}

/// Our own processes and bundles: never written to (contract "Safety" 3). Compared byte for byte.
public struct OwnApps: Sendable, Equatable {
    public static let clientBundleID = "dev.handcuffs.client"

    public var pids: Set<Int32>
    public var bundleIDs: [String]

    public init(pids: Set<Int32>, bundleIDs: [String]) {
        self.pids = pids
        self.bundleIDs = bundleIDs
    }

    public static func current() -> OwnApps {
        OwnApps(
            pids: [getpid()],
            bundleIDs: [clientBundleID] + (Bundle.main.bundleIdentifier.map { [$0] } ?? []))
    }

    public func contains(pid: Int32, bundleID: String) -> Bool {
        pids.contains(pid) || bundleIDs.contains { PrivateLatch.same($0, bundleID) }
    }
}
