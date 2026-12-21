import AppKit
import Foundation
import HCClient

// F191 batch B (docs/sprints/F191.md D17, Rev 1 B6): read-only. Builds the real catalog cold, then warm 5 more
// times, and prints counts, `truncated` and list µs (cold, warm p50), the running-apps part on its own, and for
// each ~/Applications entry and Safari whether LaunchTrust.trustedURL accepts it. Bundle ids and names are
// printed only with `--names`, to stdout for the human. It never launches, activates or reads any app's UI,
// writes no file and no log, and is never bundled.

let names = CommandLine.arguments.contains("--names")
let builder = AppCatalogBuilder.live()

func timed(_ work: () -> AppCatalogBuilder.Result) -> (AppCatalogBuilder.Result, UInt64) {
    let start = DispatchTime.now().uptimeNanoseconds
    let result = work()
    return (result, (DispatchTime.now().uptimeNanoseconds - start) / 1_000)
}

let (cold, coldUs) = timed { builder.build() }
var warm: [UInt64] = []
for _ in 0..<5 { warm.append(timed { builder.build() }.1) }
let running = AppCatalogBuilder(
    lister: EmptyLister(), reader: NoBundles(), running: AppCatalogBuilder.realRunning(), home: nil)
let (runningOnly, runningUs) = timed { running.build() }
print("apps: \(cold.entries.count) truncated: \(cold.truncated) scanned: \(cold.scanned)")
let installedCount = cold.entries.filter(\.installed).count
print("installed: \(installedCount) running-only: \(cold.entries.count - installedCount)")
print("list_us cold: \(coldUs) warm p50: \(warm.sorted()[2])")
print("running part list_us: \(runningUs) (\(runningOnly.entries.count) apps)")
if names {
    for entry in cold.entries {
        let name = entry.name ?? "-"
        print("\(entry.bundleId)\t\(name)\tinstalled=\(entry.installed)\tpids=\(entry.pids.count)")
    }
}
if let home = UserHome.current() {
    let mine = home + "/Applications/"
    let lister = AppCatalogBuilder.realLister()
    var folders = [mine]
    let top = lister.list(mine, limit: 4096)?.entries ?? []
    for entry in top where entry.isDirectory && !entry.isSymlink && !entry.name.hasSuffix(".app") {
        folders.append(mine + entry.name + "/")
    }
    for folder in folders {
        for entry in lister.list(folder, limit: 4096)?.entries ?? [] where entry.name.hasSuffix(".app") {
            let info = BundleCheck.info(folder + entry.name, reader: AppCatalogBuilder.realReader())
            guard let id = info?.bundleID else { continue }
            let ok = LaunchTrust.trustedURL(bundleID: id) != nil
            print("~/Applications \(names ? id : "entry"): launch trust: \(ok ? "ok" : "refused")")
        }
    }
} else {
    print("home: none (the ~/Applications root is dropped)")
}
let safari = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.Safari")?.path ?? "none"
let safariTrust = LaunchTrust.trustedURL(bundleID: "com.apple.Safari") != nil ? "ok" : "refused"
print("Safari: LaunchServices URL \(safari); launch trust: \(safariTrust)")

struct EmptyLister: DirectoryLister {
    func list(_ path: String, limit: Int) -> DirectoryListing? { nil }
    func resolved(_ path: String) -> String? { nil }
    func modifiedNs(_ path: String) -> Int64? { nil }
}

struct NoBundles: BundleReader {
    func contentsIsDirectory(_ bundle: String) -> Bool { false }
    func infoPlist(_ bundle: String, limit: Int) -> PlistRead { .missing }
    func isRegularFile(_ path: String) -> Bool { false }
    func displayName(_ path: String) -> String { path }
}
