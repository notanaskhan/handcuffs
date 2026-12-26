import Foundation
import HCProtocol

/// fix-actions (protocol v1.33): `put_back`, the brain's "undo that" for a trash (hc.cu.files_undo). The source
/// is one item directly inside the user's own Trash (home/.Trash resolved; the item itself, its last name kept,
/// a link never followed); the destination is resolved and confined like any change's (home, no hidden
/// component, not ~/Library) and must be free (`exists` otherwise: never over an item). The latch, Live and the
/// fence are re-read right before the move; the undo record is the move made.
extension FileConfine {
    public func resolveTrashed(_ raw: String) -> Result<String, InputReason> {
        guard raw.hasPrefix("/") || raw.hasPrefix("~/"), let path = expand(raw) else {
            return .failure(.offLimits)
        }
        let name = (path as NSString).lastPathComponent
        let folder = (path as NSString).deletingLastPathComponent
        guard Self.validName(name), let trash = Self.realpath(home + "/.Trash"),
            let parent = Self.realpath(folder), parent == trash
        else { return .failure(.offLimits) }
        let item = trash + "/" + name
        return FileItems.exists(item) ? .success(item) : .failure(.notFound)
    }
}

extension FileTools {
    func putBack(_ args: FileArgs, held: @escaping Held) -> Outcome {
        guard let raw = one(args), let rawDest = args.dest, args.name == nil, args.judged != nil else {
            return .failure(.unsupported)
        }
        let source = confine.resolveTrashed(raw)
        guard case .success(let from) = source else { return .failure(source.failureReason) }
        let target = confine.resolve(rawDest, mustExist: false)
        guard case .success(let dest) = target else { return .failure(target.failureReason) }
        if FileItems.exists(dest) || FileConfine.isLink(dest) { return .failure(.exists) }
        if let why = held() { return .failure(why) }
        guard (try? fm.moveItem(atPath: from, toPath: dest)) != nil else { return .failure(.failed) }
        return .success(FileOutcome(undo: Self.undo([(from, dest)])))
    }
}
