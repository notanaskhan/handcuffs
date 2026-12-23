import Foundation

/// file-tools (protocol v1.18, ADR 0079): the `files` member's args (inside `input.args.files`) and its answer
/// (`input_result.files`). Closed values; every path and name is the user's own data, never logged.
public enum FileOp: String, Codable, Sendable, CaseIterable {
    case stat, list, reveal, open
    case newFolder = "new_folder"
    case move, rename, zip, trash, screenshot
}

public enum FileWindow: String, Codable, Sendable {
    case front, screen
}

/// The read-only stat step's facts the gate decided on; the client re-reads them right before the effect.
public struct FileJudged: Codable, Sendable, Equatable {
    public var count: Int
    public var overwrite: Bool
    public var runnable: Bool

    public init(count: Int, overwrite: Bool, runnable: Bool) {
        self.count = count
        self.overwrite = overwrite
        self.runnable = runnable
    }
}

public struct FileArgs: Codable, Sendable, Equatable {
    public var op: FileOp
    public var paths: [String]
    @Nullable public var dest: String?
    @Nullable public var name: String?
    @Nullable public var window: FileWindow?
    @Nullable public var judged: FileJudged?

    public init(
        op: FileOp, paths: [String], dest: String? = nil, name: String? = nil, window: FileWindow? = nil,
        judged: FileJudged? = nil
    ) {
        self.op = op
        self.paths = paths
        self.dest = dest
        self.name = name
        self.window = window
        self.judged = judged
    }
}

public struct FileFacts: Codable, Sendable, Equatable {
    public var count: Int
    @Nullable public var folder: String?
    public var overwrite: Bool
    public var runnable: Bool

    public init(count: Int, folder: String?, overwrite: Bool, runnable: Bool) {
        self.count = count
        self.folder = folder
        self.overwrite = overwrite
        self.runnable = runnable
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
            ], displayStyle: .struct)
    }
}
