import Darwin
import Foundation

/// F159 (ADR 0063): the release bundle's brain is the relocatable CPython inside the signed bundle.
///
/// Info.plist `HCBrainRuntime` names the interpreter relative to `Contents/Resources` (for example
/// `brain/python/bin/python3.14`). No absolute path, no `..`, no empty or `.` component. The interpreter must be a
/// regular file (not a symlink), executable, owned by the user or root and not group/world-writable, and its
/// directory and the Resources directory must be owned by the user or root and not group/world-writable.
/// It runs as `<python> -I -B -m hc.entry session`: `-I` (isolated: no PYTHON* variables, no user site, no cwd on
/// sys.path) and `-B` (never write bytecode into the signed bundle; the build precompiles it).
extension BrainLocator {
    public static let runtimeKey = "HCBrainRuntime"
    public static let runtimeFlags = ["-I", "-B", "-m", "hc.entry"]

    static func bundled(relative: String, resources: String?, uid: uid_t) -> Result<BrainLocation, Refusal> {
        guard let resources, resources.hasPrefix("/") else { return .failure(.missing) }
        guard !relative.isEmpty, !relative.hasPrefix("/") else { return .failure(.notAbsolute) }
        let parts = relative.split(separator: "/", omittingEmptySubsequences: false)
        guard parts.allSatisfy({ !$0.isEmpty && $0 != "." && $0 != ".." }) else {
            return .failure(.notAbsolute)
        }
        let path = resources + "/" + relative
        var info = stat()
        guard lstat(path, &info) == 0 else { return .failure(.missing) }
        if (info.st_mode & S_IFMT) == S_IFLNK { return .failure(.symlink) }
        if let refusal = fileRefusal(info, uid: uid) { return .failure(refusal) }
        let parent = (path as NSString).deletingLastPathComponent
        guard dirSafe(parent, uid: uid), dirSafe(resources, uid: uid) else { return .failure(.parentUnsafe) }
        return .success(BrainLocation(path: path, leading: runtimeFlags))
    }
}
