import CoreGraphics
import Foundation
import HCProtocol

/// file-tools (ADR 0079): the `files` member's effects. Every path is re-resolved and re-confined here
/// (FileConfine) right before its effect, the judged stat facts are re-read (a mismatch is `stale`), and
/// `held` (the stopped latch, Live, the task fence) is re-read before every single effect. Never a permanent
/// delete: `trash` and an approved overwrite move items to the Trash (FileManager.trashItem). The OS seams
/// (Finder reveal, open, ditto) are closures so tests run on temp folders; the screenshot's capture is the
/// service's own (CuFiles), through the capture exclusions.
public struct FileWorld: Sendable {
    public var reveal: @Sendable (URL) -> Bool
    public var open: @Sendable (URL) -> Bool
    /// ditto -c -k --keepParent src archive (a .zip next to the item)
    public var zip: @Sendable (String, String) -> Bool
    /// Moves the item to the Trash (FileManager.trashItem); its place in the Trash, or nil when it failed.
    public var trash: @Sendable (URL) -> String?
    public var now: @Sendable () -> Date

    public init(
        reveal: @escaping @Sendable (URL) -> Bool, open: @escaping @Sendable (URL) -> Bool,
        zip: @escaping @Sendable (String, String) -> Bool, trash: @escaping @Sendable (URL) -> String?,
        now: @escaping @Sendable () -> Date = { Date() }
    ) {
        self.reveal = reveal
        self.open = open
        self.zip = zip
        self.trash = trash
        self.now = now
    }
}

public struct FileTools: Sendable {
    public typealias Held = () -> InputReason?
    public typealias Outcome = Result<FileOutcome, InputReason>
    let confine: FileConfine
    let world: FileWorld
    var fm: FileManager { .default }

    public init(confine: FileConfine, world: FileWorld) {
        self.confine = confine
        self.world = world
    }

    /// Every operation but `screenshot` (see `screenshot`).
    public func run(_ args: FileArgs, held: Held) -> Outcome {
        guard (args.op == .stat) == (args.judged == nil), !args.paths.isEmpty else {
            return .failure(.unsupported)
        }
        switch args.op {
        case .stat: return stat(args)
        case .list: return list(args)
        case .reveal, .open: return show(args, held: held)
        case .newFolder: return newFolder(args, held: held)
        case .move, .rename: return move(args, held: held)
        case .trash: return trash(args, held: held)
        case .zip: return zip(args, held: held)
        case .screenshot: return .failure(.unsupported)
        }
    }

    func one(_ args: FileArgs) -> String? { args.paths.count == 1 ? args.paths[0] : nil }

    func stat(_ args: FileArgs) -> Outcome {
        var resolved: [String] = []
        for raw in args.paths {
            switch confine.resolve(raw, mustExist: true) {
            case .failure(let why): return .failure(why)
            case .success(let path): resolved.append(path)
            }
        }
        var overwrite = false
        if args.dest != nil || args.name != nil, let source = resolved.first {
            let op: FileOp = args.name != nil ? .rename : .move
            guard case .success(let dest) = destination(args, op: op, source: source) else {
                return .failure(.offLimits)
            }
            overwrite = FileFactsReader.overwrites(source, dest)
        }
        let facts = FileFacts(
            count: resolved.count, folder: FileFactsReader.folder(resolved), overwrite: overwrite,
            runnable: resolved.contains(where: FileFactsReader.runnable))
        return .success(FileOutcome(facts: facts))
    }

    func list(_ args: FileArgs) -> Outcome {
        guard let raw = one(args) else { return .failure(.unsupported) }
        let resolved = confine.resolve(raw, mustExist: true, allowHome: true)
        guard case .success(let folder) = resolved else { return .failure(resolved.failureReason) }
        guard let got = FileFactsReader.list(folder) else { return .failure(.notFound) }
        return .success(FileOutcome(items: got.items, more: got.more))
    }

    func show(_ args: FileArgs, held: Held) -> Outcome {
        guard let raw = one(args), let judged = args.judged else { return .failure(.unsupported) }
        let resolved = confine.resolve(raw, mustExist: true, allowHome: args.op == .reveal)
        guard case .success(let path) = resolved else { return .failure(resolved.failureReason) }
        if args.op == .open, FileFactsReader.runnable(path) != judged.runnable { return .failure(.stale) }
        if let why = held() { return .failure(why) }
        let url = URL(fileURLWithPath: path)
        return (args.op == .open ? world.open(url) : world.reveal(url))
            ? .success(FileOutcome()) : .failure(.failed)
    }

    func newFolder(_ args: FileArgs, held: Held) -> Outcome {
        guard let raw = one(args) else { return .failure(.unsupported) }
        let resolved = confine.resolve(raw, mustExist: false)
        guard case .success(let path) = resolved else { return .failure(resolved.failureReason) }
        if fm.fileExists(atPath: path) || FileConfine.isLink(path) { return .failure(.exists) }
        if let why = held() { return .failure(why) }
        do {
            try fm.createDirectory(atPath: path, withIntermediateDirectories: false)
        } catch {
            return .failure(.notFound)  // the parent folder isn't there
        }
        return .success(FileOutcome(undo: Self.undo([(nil, path)])))
    }

    func destination(_ args: FileArgs, op: FileOp, source: String) -> Result<String, InputReason> {
        if op == .rename {
            guard let name = args.name, FileConfine.validName(name) else { return .failure(.unsupported) }
        }
        var dest: String?
        if op == .move {
            guard let raw = args.dest else { return .failure(.unsupported) }
            let resolved = confine.resolve(raw, mustExist: false, allowHome: true)
            guard case .success(let path) = resolved else { return .failure(resolved.failureReason) }
            dest = path
        }
        guard let target = FileFactsReader.target(of: source, op: op, dest: dest, name: args.name),
            confine.confined(target, allowHome: false)
        else { return .failure(.offLimits) }
        return .success(target)
    }

    func move(_ args: FileArgs, held: Held) -> Outcome {
        guard let raw = one(args), let judged = args.judged else { return .failure(.unsupported) }
        let resolved = confine.resolve(raw, mustExist: true)
        guard case .success(let source) = resolved else { return .failure(resolved.failureReason) }
        let target = destination(args, op: args.op, source: source)
        guard case .success(let dest) = target else { return .failure(target.failureReason) }
        let overwrite = FileFactsReader.overwrites(source, dest)
        if overwrite != judged.overwrite { return .failure(.stale) }
        var moves: [(String?, String?)] = []
        if overwrite {  // approved: the old item goes to the Trash first (it can be put back), never deleted
            if let why = held() { return .failure(why) }
            guard let trashed = world.trash(URL(fileURLWithPath: dest)) else { return .failure(.failed) }
            moves.append((dest, trashed))
        }
        if let why = held() { return .failure(why) }
        guard (try? fm.moveItem(atPath: source, toPath: dest)) != nil else { return .failure(.failed) }
        moves.append((source, dest))
        return .success(FileOutcome(undo: Self.undo(moves)))
    }

    func trash(_ args: FileArgs, held: Held) -> Outcome {
        guard let judged = args.judged else { return .failure(.unsupported) }
        var resolved: [String] = []
        for raw in args.paths {
            let got = confine.resolve(raw, mustExist: true)
            guard case .success(let path) = got else { return .failure(got.failureReason) }
            resolved.append(path)
        }
        if resolved.count != judged.count || Set(resolved).count != resolved.count { return .failure(.stale) }
        var moves: [(String?, String?)] = []
        for path in resolved {
            if let why = held() {
                return moves.isEmpty ? .failure(why) : .success(FileOutcome(undo: Self.undo(moves)))
            }
            guard let trashed = world.trash(URL(fileURLWithPath: path)) else {
                return moves.isEmpty ? .failure(.failed) : .success(FileOutcome(undo: Self.undo(moves)))
            }
            moves.append((path, trashed))
        }
        return .success(FileOutcome(undo: Self.undo(moves)))
    }

    func zip(_ args: FileArgs, held: Held) -> Outcome {
        guard let raw = one(args) else { return .failure(.unsupported) }
        let resolved = confine.resolve(raw, mustExist: true)
        guard case .success(let source) = resolved else { return .failure(resolved.failureReason) }
        let parent = (source as NSString).deletingLastPathComponent
        let base = (source as NSString).lastPathComponent
        let archive = unique(in: parent, base: base, ext: "zip")
        guard confine.confined(archive, allowHome: false) else { return .failure(.offLimits) }
        if let why = held() { return .failure(why) }
        guard world.zip(source, archive) else { return .failure(.failed) }
        return .success(FileOutcome(undo: Self.undo([(nil, archive)])))
    }

    /// `name.ext`, else `name 2.ext`, `name 3.ext` … (never over an existing item).
    func unique(in folder: String, base: String, ext: String) -> String {
        for n in 1...999 {
            let name = n == 1 ? "\(base).\(ext)" : "\(base) \(n).\(ext)"
            let path = (folder as NSString).appendingPathComponent(name)
            if !fm.fileExists(atPath: path) && !FileConfine.isLink(path) { return path }
        }
        return (folder as NSString).appendingPathComponent("\(base) \(UUID().uuidString).\(ext)")
    }

    /// Undo records the wire can carry (paths of at most 1,024 characters with no control characters).
    static func undo(_ moves: [(String?, String?)]) -> [FileMove] {
        func ok(_ p: String?) -> Bool {
            p == nil
                || (p!.count <= 1024 && !p!.isEmpty
                    && !p!.unicodeScalars.contains { $0.value < 0x20 || $0.value == 0x7F })
        }
        return moves.filter { ok($0.0) && ok($0.1) }.prefix(100).map { FileMove(src: $0.0, dst: $0.1) }
    }
}

extension Result {
    var failureReason: Failure {
        if case .failure(let why) = self { return why }
        preconditionFailure("not a failure")
    }
}
