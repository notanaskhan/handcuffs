import Darwin
import Foundation

/// F101 (§ 3.2, Rev 2 R11): where the dev build's brain is, checked before every spawn.
///
/// The path comes only from the app's Info.plist key `HCBrainExecutable` (written by the dev bundle script as
/// `<checkout>/.venv/bin/hc`); there is no environment override (an app started from Finder gets no env, and an
/// env path would let anything redirect the app). Checks:
/// - the executable: absolute; `lstat` a regular file, not a symlink; executable; owned by the user or root;
///   not group- or world-writable. Its parent directory: owned by the user or root, not group/world-writable.
/// - the interpreter on its `#!` line (uv makes `.venv/bin/python` a symlink into its managed Python store):
///   the first line is at most 512 bytes and names an absolute path; it is resolved with `realpath` once; the
///   resolved file must be a regular, executable file owned by the user or root and not group/world-writable,
///   and every directory from `/` down to it must be owned by the user or root and not group/world-writable.
/// F159: a release bundle names `HCBrainRuntime` instead, the bundled interpreter inside the signed bundle
/// (`BrainLocator+Bundled.swift`); it wins over `HCBrainExecutable`.
public enum BrainLocator {
    public static let infoKey = "HCBrainExecutable"
    static let shebangMax = 512

    public enum Refusal: String, Error, Equatable {
        case missing, notAbsolute, notRegular, symlink, notExecutable, owner, writable
        case parentUnsafe, shebang, interpreterUnsafe
    }

    public static func locate(
        info: [String: Any], resources: String? = Bundle.main.resourcePath, uid: uid_t = getuid()
    ) -> Result<BrainLocation, Refusal> {
        if let runtime = info[runtimeKey] as? String {
            return bundled(relative: runtime, resources: resources, uid: uid)
        }
        guard let path = info[infoKey] as? String, !path.isEmpty else { return .failure(.missing) }
        return check(path: path, uid: uid)
    }

    public static func check(path: String, uid: uid_t = getuid()) -> Result<BrainLocation, Refusal> {
        guard path.hasPrefix("/") else { return .failure(.notAbsolute) }
        var info = stat()
        guard lstat(path, &info) == 0 else { return .failure(.missing) }
        if (info.st_mode & S_IFMT) == S_IFLNK { return .failure(.symlink) }
        if let refusal = fileRefusal(info, uid: uid) { return .failure(refusal) }
        let parent = (path as NSString).deletingLastPathComponent
        guard dirSafe(parent, uid: uid) else { return .failure(.parentUnsafe) }
        guard let interpreter = shebang(path) else { return .failure(.shebang) }
        guard let resolved = realpath(interpreter, nil) else { return .failure(.interpreterUnsafe) }
        let target = String(cString: resolved)
        free(resolved)
        var targetInfo = stat()
        guard stat(target, &targetInfo) == 0, fileRefusal(targetInfo, uid: uid) == nil else {
            return .failure(.interpreterUnsafe)
        }
        var dir = (target as NSString).deletingLastPathComponent
        while true {
            guard dirSafe(dir, uid: uid) else { return .failure(.interpreterUnsafe) }
            if dir == "/" || dir.isEmpty { break }
            dir = (dir as NSString).deletingLastPathComponent
        }
        return .success(BrainLocation(path: path))
    }

    static func fileRefusal(_ info: stat, uid: uid_t) -> Refusal? {
        if (info.st_mode & S_IFMT) != S_IFREG { return .notRegular }
        if info.st_mode & (S_IXUSR | S_IXGRP | S_IXOTH) == 0 { return .notExecutable }
        if info.st_uid != uid && info.st_uid != 0 { return .owner }
        if info.st_mode & (S_IWGRP | S_IWOTH) != 0 { return .writable }
        return nil
    }

    static func dirSafe(_ path: String, uid: uid_t) -> Bool {
        var info = stat()
        guard stat(path, &info) == 0, (info.st_mode & S_IFMT) == S_IFDIR else { return false }
        return (info.st_uid == uid || info.st_uid == 0) && info.st_mode & (S_IWGRP | S_IWOTH) == 0
    }

    /// The absolute interpreter path on the file's first line, or nil.
    static func shebang(_ path: String) -> String? {
        guard let handle = FileHandle(forReadingAtPath: path) else { return nil }
        defer { try? handle.close() }
        guard let data = try? handle.read(upToCount: shebangMax + 1) else { return nil }
        guard let newline = data.firstIndex(of: 0x0A), newline <= shebangMax else { return nil }
        guard let line = String(data: data[data.startIndex..<newline], encoding: .utf8), line.hasPrefix("#!")
        else { return nil }
        let command = line.dropFirst(2).trimmingCharacters(in: .whitespaces)
        guard let first = command.split(separator: " ").first, first.hasPrefix("/") else { return nil }
        return String(first)
    }
}
