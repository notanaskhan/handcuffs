import Foundation

/// file-tools (protocol v1.18, ADR 0079): the `files` member's args (inside `input.args.files`) and its answer
/// (`input_result.files`). Closed values; every path and name is the user's own data, never logged.
public enum FileOp: String, Codable, Sendable, CaseIterable {
    case stat, list, reveal, open
    case newFolder = "new_folder"
    case move, rename, zip, trash, screenshot
    case putBack = "put_back"  // v1.32 (fix-actions): an undo's way out of the user's Trash
}

public enum FileWindow: String, Codable, Sendable {
    case front, screen
}

public enum FileStatKind: String, Codable, Sendable {
    case folder, file, app, alias, link, other
}

/// Security pass 2026-12-24: one item as the client resolved it (a symbolic link's own place for trash / move /
/// rename; an alias's target for open), its display name, kind, how many items a folder holds (nested, capped at
/// 10,000) and its identity (`dev:inode`). The brain binds these into `judged`; the client re-reads them.
public struct FileStatItem: Codable, Sendable, Equatable {
    public var path: String
    public var name: String
    public var kind: FileStatKind
    @Nullable public var inside: Int?
    public var id: String

    public init(path: String, name: String, kind: FileStatKind, inside: Int?, id: String) {
        self.path = path
        self.name = name
        self.kind = kind
        self.inside = inside
        self.id = id
    }
}

/// The read-only stat step's facts the gate decided on; the client re-reads them right before the effect.
public struct FileJudged: Codable, Sendable, Equatable {
    public var count: Int
    public var overwrite: Bool
    public var runnable: Bool
    public var items: [FileStatItem]

    public init(count: Int, overwrite: Bool, runnable: Bool, items: [FileStatItem] = []) {
        self.count = count
        self.overwrite = overwrite
        self.runnable = runnable
        self.items = items
    }
}

public struct FileArgs: Codable, Sendable, Equatable {
    public var op: FileOp
    public var paths: [String]
    @Nullable public var dest: String?
    @Nullable public var name: String?
    @Nullable public var window: FileWindow?
    @Nullable public var judged: FileJudged?
    /// A stat's: the operation it checks for (open follows aliases; trash, move and rename act on links).
    @Nullable public var purpose: FileOp?

    public init(
        op: FileOp, paths: [String], dest: String? = nil, name: String? = nil, window: FileWindow? = nil,
        judged: FileJudged? = nil, purpose: FileOp? = nil
    ) {
        self.op = op
        self.paths = paths
        self.dest = dest
        self.name = name
        self.window = window
        self.judged = judged
        self.purpose = purpose
    }
}

public struct FileFacts: Codable, Sendable, Equatable {
    public var count: Int
    @Nullable public var folder: String?
    public var overwrite: Bool
    public var runnable: Bool
    public var items: [FileStatItem]

    public init(count: Int, folder: String?, overwrite: Bool, runnable: Bool, items: [FileStatItem] = []) {
        self.count = count
        self.folder = folder
        self.overwrite = overwrite
        self.runnable = runnable
        self.items = items
    }
}

public enum FileKind: String, Codable, Sendable {
    case folder, file, app, alias, other
}

public struct FileItem: Codable, Sendable, Equatable {
    public var name: String
    public var kind: FileKind
    @Nullable public var bytes: Int?
    @Nullable public var modified: String?
    @Nullable public var added: String?

    public init(name: String, kind: FileKind, bytes: Int?, modified: String?, added: String?) {
        self.name = name
        self.kind = kind
        self.bytes = bytes
        self.modified = modified
        self.added = added
    }
}

/// One undo record: `src` → `dst` (`src` nil: created; a trash's `dst` is its place in the Trash).
public struct FileMove: Codable, Sendable, Equatable {
    @Nullable public var src: String?
    @Nullable public var dst: String?

    public init(src: String?, dst: String?) {
        self.src = src
        self.dst = dst
    }
}

public struct FileOutcome: Codable, Sendable, Equatable {
    @Nullable public var facts: FileFacts?
    @Nullable public var items: [FileItem]?
    @Nullable public var more: Int?
    @Nullable public var undo: [FileMove]?

    public init(facts: FileFacts? = nil, items: [FileItem]? = nil, more: Int? = nil, undo: [FileMove]? = nil)
    {
        self.facts = facts
        self.items = items
        self.more = more
        self.undo = undo
    }
}

/// file-tools: counts only in a repr (file names are personal data).
extension InputResultBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "actionId": actionId, "status": status.rawValue, "reason": reason?.rawValue as Any,
                "ms": ms as Any, "items": files?.items?.count as Any, "undo": files?.undo?.count as Any,
                // v1.22 (ADR 0085): counts only (titles, names and addresses are personal data)
                "events": integration?.events?.count as Any,
                "reminders": integration?.reminders?.count as Any,
                "contacts": integration?.contacts?.count as Any,
            ], displayStyle: .struct)
    }
}
