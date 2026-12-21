import Darwin

/// F191 D5: the current user's home, from the password database (`getpwuid(getuid())->pw_dir`), never the
/// environment (whoever spawned the client sets that). It must be absolute, have no `..`, `.` or empty
/// component and equal its own symlink-resolved path; otherwise it is nil and the `~/Applications` root is
/// dropped (fail closed). Compiled and type-checked; `resolve` is the tested rule.
public enum UserHome {
    public static func current() -> String? {
        guard let entry = getpwuid(getuid()), let dir = entry.pointee.pw_dir else { return nil }
        let pwDir = String(cString: dir)
        guard let real = realpath(pwDir, nil) else { return resolve(pwDir: pwDir, resolved: nil) }
        defer { free(real) }
        return resolve(pwDir: pwDir, resolved: String(cString: real))
    }

    public static func resolve(pwDir: String?, resolved: String?) -> String? {
        guard let pwDir, let resolved, pwDir.hasPrefix("/"), pwDir.count > 1 else { return nil }
        let parts = pwDir.dropFirst().split(separator: "/", omittingEmptySubsequences: false)
        guard parts.allSatisfy({ !$0.isEmpty && $0 != "." && $0 != ".." }) else { return nil }
        return pwDir == resolved ? pwDir : nil
    }
}
