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
/// ditto(1): `ditto -c -k --keepParent src archive.zip` (PKZip archive, the parent folder's name embedded).
enum FileWiring {
    static let ditto = "/usr/bin/ditto"
    /// The step waits at most this long (the brain's answer window is 4.5 s); a bigger archive keeps going in
    /// the background and appears when ditto finishes (it only ever creates the new .zip).
    static let zipWaitSeconds = 3.0

    static func tools(home: String, bundlePath: String) -> FileTools {
        let confine = FileConfine(home: home, forbidden: [bundlePath])
        let world = FileWorld(
            reveal: { url in
                DispatchQueue.main.async { NSWorkspace.shared.activateFileViewerSelecting([url]) }
                return true
            },
            open: { NSWorkspace.shared.open($0) },
            zip: { zip($0, $1) }, trash: { trash($0) })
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

    /// ditto with fixed arguments (never a shell); a bounded wait for small items.
    static func zip(_ source: String, _ archive: String) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: ditto)
        process.arguments = ["-c", "-k", "--keepParent", source, archive]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        let done = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in done.signal() }
        do { try process.run() } catch { return false }
        if done.wait(timeout: .now() + zipWaitSeconds) == .timedOut { return true }  // still zipping
        return process.terminationStatus == 0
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
