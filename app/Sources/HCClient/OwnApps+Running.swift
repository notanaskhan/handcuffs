import AppKit

extension OwnApps {
    /// The pids of the running menu-bar app (`appBundleID`); read once per `current()`, at the client's start
    /// (the app outlives its client: the client is a child of its tree).
    /// https://developer.apple.com/documentation/appkit/nsrunningapplication/runningapplications(withbundleidentifier:)
    public static func runningAppPIDs() -> Set<Int32> {
        Set(
            NSRunningApplication.runningApplications(withBundleIdentifier: appBundleID).map(
                \.processIdentifier))
    }
}
