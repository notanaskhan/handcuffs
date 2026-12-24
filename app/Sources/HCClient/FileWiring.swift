import AppKit
import CoreGraphics
import Foundation
import HCCapture

/// file-tools (ADR 0079): the real OS seams behind `FileTools` and the front-window frame. Built only by
/// `CuWiring`; compiled, never run by tests.
///
/// Apple docs (checked 2026-12-24):
/// https://developer.apple.com/documentation/appkit/nsworkspace/activatefileviewerselecting(_:)
/// https://developer.apple.com/documentation/appkit/nsworkspace/open(_:)
/// https://developer.apple.com/documentation/coregraphics/cgwindowlistcopywindowinfo(_:_:)
/// zip(1): `zip -r -q -y -X archive name -x '.*' '*/.*'` (links stored as links, dot files left out).
enum FileWiring {
    static let zipTool = "/usr/bin/zip"
    /// The step waits at most this long (the brain's answer window is 4.5 s); a bigger archive keeps going in
    /// the background and appears when ditto finishes (it only ever creates the new .zip).
    static let zipWaitSeconds = 3.0

    static func tools(home: String, bundlePath: String) -> FileTools {
        let confine = FileConfine(home: home, forbidden: [bundlePath])
        let world = FileWorld(
            // G-O8: no main-queue work in the act path (the client runs no main loop when the overlay is off);
            // NSWorkspace is safe to call from any thread
            reveal: { url in
                NSWorkspace.shared.selectFile(
                    url.path, inFileViewerRootedAtPath: url.deletingLastPathComponent().path)
            },
            open: { NSWorkspace.shared.open($0) },
            zip: { zip($0, $1, $2) }, trash: { trash($0) }, defaultApp: { defaultApp($0) })
        return FileTools(confine: confine, world: world)
    }

    /// FileManager.trashItem: to the Trash, never a permanent delete; nil when it couldn't (e.g. no Trash on
    /// that volume). https://developer.apple.com/documentation/foundation/filemanager/trashitem(at:resultingitemurl:)
    static func trash(_ url: URL) -> String? {
        var trashed: NSURL?
        guard (try? FileManager.default.trashItem(at: url, resultingItemURL: &trashed)) != nil else {
            return nil
        }
        return trashed?.path ?? ""
    }

    /// zip(1) with fixed arguments (never a shell), run in the item's folder so the archive holds `name/…`;
    /// `-y` stores links as links (never their targets), `-x '.*' '*/.*'` leaves every dot file and folder
    /// out (security pass M3). Watched until it ends (security pass M4): a stop, the end of Live or a newer
    /// task terminates it and removes the partial archive. The step itself waits at most `zipWaitSeconds`.
    static func zip(_ source: String, _ archive: String, _ held: @escaping FileTools.Held) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: zipTool)
        process.currentDirectoryURL = URL(fileURLWithPath: (source as NSString).deletingLastPathComponent)
        process.arguments = [
            "-r", "-q", "-y", "-X", archive, (source as NSString).lastPathComponent, "-x", ".*", "*/.*",
        ]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do { try process.run() } catch { return false }
        let ended = ZipWatch.watch(
            running: { process.isRunning }, held: held, waitMs: Int(zipWaitSeconds * 1000),
            stop: {
                // G-O6: the zip child only (SIGTERM to its pid), never this app
                if process.isRunning { kill(process.processIdentifier, SIGTERM) }
                // our own partial archive (made by this step), never a user file
                try? FileManager.default.removeItem(atPath: archive)
            })
        switch ended {
        case .finished: return process.terminationStatus == 0
        case .stopped: return false
        case .stillRunning: return true
        }
    }

    /// NSWorkspace.urlForApplication(toOpen:) → the default app's bundle id.
    /// https://developer.apple.com/documentation/appkit/nsworkspace/urlforapplication(toopen:)-7qkzf
    static func defaultApp(_ url: URL) -> String? {
        NSWorkspace.shared.urlForApplication(toOpen: url).flatMap { Bundle(url: $0)?.bundleIdentifier }
    }

    /// The owners of every on-screen normal (layer 0) window (security pass M5: no full-screen shot while any of
    /// them shows a private browsing window).
    static func visibleApps() -> [Int32] {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return []
        }
        var seen: [Int32] = []
        for info in list where (info[kCGWindowLayer as String] as? Int) == 0 {
            if let pid = info[kCGWindowOwnerPID as String] as? Int32, !seen.contains(pid) { seen.append(pid) }
        }
        return seen
    }

    /// The app's frontmost normal (layer 0) on-screen window, global points, top-left origin.
    static func frontWindowFrame(_ pid: Int32) -> CaptureRect? {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        for info in list {
            guard (info[kCGWindowOwnerPID as String] as? Int32) == pid,
                (info[kCGWindowLayer as String] as? Int) == 0,
                let bounds = info[kCGWindowBounds as String] as? NSDictionary,
                let rect = CGRect(dictionaryRepresentation: bounds as CFDictionary)
            else { continue }
            return CaptureRect(x: rect.minX, y: rect.minY, w: rect.width, h: rect.height)
        }
        return nil
    }
}
