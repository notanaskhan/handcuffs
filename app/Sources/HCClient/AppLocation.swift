import Darwin

/// F191 D6 and Rev 1 R1 (ADR 0061): where an app may live, one rule for the catalog and for LaunchTrust (I4).
///
/// Roots: `/Applications/`, `/System/Applications/`, `/System/Library/CoreServices/` and the current user's
/// `<home>/Applications/` (`UserHome`, never `$HOME`). A bundle counts iff its path is `<root><X>.app` or
/// `<root><F>/<X>.app`: no `..`, `.` or empty component, `<F>` and `<X>` not hidden (no leading `.`), `<F>` not
/// itself an `.app`. Deeper is refused, and so is anything reached through a symlink (the callers compare the
/// path with its resolved form), with one exception: Apple's cryptex link for Safari (`appleLink`), a root-owned
/// link `/Applications/<X>.app` whose resolved path is exactly `cryptexRoot + <X>.app`. `cryptexRoot` is only
/// ever the resolved side of that link, never a root of its own. Pure; tested.
public enum AppLocation {
    public static let fixedRoots = [
        "/Applications/", "/System/Applications/", "/System/Library/CoreServices/",
    ]
    public static let cryptexRoot = "/System/Volumes/Preboot/Cryptexes/App/System/Applications/"

    /// The roots in name-precedence order; the home root only for a home that adds a root of its own.
    public static func roots(home: String?) -> [String] {
        guard let home else { return fixedRoots }
        let mine = home + "/Applications/"
        return fixedRoots.contains(mine) || mine == cryptexRoot ? fixedRoots : fixedRoots + [mine]
    }

    /// The pure D6 rule.
    public static func allowed(_ path: String, home: String?) -> Bool {
        for root in roots(home: home) where path.hasPrefix(root) {
            let parts = path.dropFirst(root.count).split(separator: "/", omittingEmptySubsequences: false)
            guard parts.count == 1 || parts.count == 2, parts.allSatisfy(clean) else { return false }
            guard let bundle = parts.last, bundle.hasSuffix(".app"), bundle.count > 4 else { return false }
            return parts.count == 1 || !parts[0].hasSuffix(".app")
        }
        return false
    }

    /// Apple's cryptex link (Safari): the only symlink either rule accepts.
    public static func appleLink(unresolved: String, resolved: String, linkOwner: uid_t?) -> Bool {
        guard linkOwner == 0, unresolved.hasPrefix("/Applications/") else { return false }
        let name = unresolved.dropFirst("/Applications/".count)
        guard !name.contains("/"), clean(name), name.hasSuffix(".app"), name.count > 4 else { return false }
        return resolved == cryptexRoot + name
    }

    /// A path component that is neither empty, `.`, `..` nor hidden.
    static func clean(_ part: Substring) -> Bool {
        !part.isEmpty && !part.hasPrefix(".")
    }
}
