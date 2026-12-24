import Foundation
import HCProtocol

/// file-tools (ADR 0079): the read-only side: the stat facts the gate judges (count, folder, overwrite,
/// runnable) and a folder's listing (names, kinds, sizes, dates added and modified, newest first). Only
/// FileManager reads; nothing is written.
public enum FileFactsReader {
    public static let listMax = 200
    /// The display name of the folder the items are in ("Downloads"), or "several folders".
    public static func folder(_ paths: [String]) -> String? {
        let parents = Set(paths.map { ($0 as NSString).deletingLastPathComponent })
        guard parents.count == 1, let parent = parents.first else {
            return parents.isEmpty ? nil : "several folders"
        }
        return String(FileManager.default.displayName(atPath: parent).prefix(80))
    }

    /// Where a move or rename lands: into `dest` when it is an existing folder, else `dest` itself.
    public static func target(of source: String, op: FileOp, dest: String?, name: String?) -> String? {
        switch op {
        case .rename:
            guard let name else { return nil }
            return ((source as NSString).deletingLastPathComponent as NSString).appendingPathComponent(name)
        case .move:
            guard let dest else { return nil }
            var isDir: ObjCBool = false
            if FileManager.default.fileExists(atPath: dest, isDirectory: &isDir), isDir.boolValue {
                return (dest as NSString).appendingPathComponent((source as NSString).lastPathComponent)
            }
            return dest
        default: return nil
        }
    }

    /// The destination exists and is not the item itself (a case-only rename on a case-insensitive volume).
    public static func overwrites(_ source: String, _ target: String) -> Bool {
        guard FileManager.default.fileExists(atPath: target) || FileConfine.isLink(target) else {
            return false
        }
        let a = try? FileManager.default.attributesOfItem(atPath: source)
        let b = try? FileManager.default.attributesOfItem(atPath: target)
        let same =
            (a?[.systemFileNumber] as? NSNumber) == (b?[.systemFileNumber] as? NSNumber)
            && (a?[.systemNumber] as? NSNumber) == (b?[.systemNumber] as? NSNumber)
        return !same
    }

    static let minute: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm"
        return f
    }()

    static func stamp(_ date: Date?) -> String? { date.map { minute.string(from: $0) } }

    /// The folder's visible items, newest first (date added, else modified), at most `listMax`.
    public static func list(_ folder: String) -> (items: [FileItem], more: Int)? {
        let keys: [URLResourceKey] = [
            .isDirectoryKey, .isSymbolicLinkKey, .isRegularFileKey, .fileSizeKey, .contentModificationDateKey,
            .addedToDirectoryDateKey,
        ]
        guard
            let urls = try? FileManager.default.contentsOfDirectory(
                at: URL(fileURLWithPath: folder, isDirectory: true), includingPropertiesForKeys: keys,
                options: [.skipsHiddenFiles])
        else { return nil }
        var rows: [(FileItem, Date)] = []
        for url in urls {
            let values = try? url.resourceValues(forKeys: Set(keys))
            let link = values?.isSymbolicLink == true
            let dir = values?.isDirectory == true
            let kind: FileKind =
                link
                ? .alias
                : dir
                    ? (url.pathExtension.lowercased() == "app" ? .app : .folder)
                    : values?.isRegularFile == true ? .file : .other
            let name = String(url.lastPathComponent.prefix(255))
            guard !name.isEmpty else { continue }
            let added = values?.addedToDirectoryDate
            let modified = values?.contentModificationDate
            let bytes = kind == .file ? values?.fileSize : nil
            rows.append(
                (
                    FileItem(
                        name: name, kind: kind, bytes: bytes, modified: stamp(modified), added: stamp(added)),
                    added ?? modified ?? .distantPast
                ))
        }
        rows.sort { $0.1 != $1.1 ? $0.1 > $1.1 : $0.0.name < $1.0.name }
        return (rows.prefix(listMax).map(\.0), max(0, rows.count - listMax))
    }
}
