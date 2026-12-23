import Darwin
import Foundation
import HCProtocol

/// file-tools (ADR 0079 § 2): every path the brain sends is resolved here, in the client, and confined to the
/// user's home folder. Re-run right before every effect (never cached from the stat step).
///
/// - `~`, `~/…` and a relative path are under home; an absolute path is taken as given. `~user` is refused.
/// - The deepest existing ancestor is resolved with realpath(3) (every symbolic link, `.` and `..`), then the
///   remaining (not yet existing) components are appended, each checked like a name: so a link can't point
///   the result anywhere else, and the effect always runs on the resolved path.
/// - The result must be home or under it, with no hidden (dot) component below home, not ~/Library or under
///   it, and not one of the forbidden roots (handcuffs' own app bundle and data). Comparisons are casefolded
///   (APFS is case-insensitive by default), so `~/LIBRARY` is ~/Library.
public struct FileConfine: Sendable {
    public let home: String  // realpath of the home folder, no trailing slash
    public let forbidden: [String]  // resolved, casefolded roots that are never touched

    public init(home: String, forbidden: [String] = []) {
        let real = Self.realpath(home) ?? home
        self.home = real.count > 1 && real.hasSuffix("/") ? String(real.dropLast()) : real
        self.forbidden = forbidden.map { (Self.realpath($0) ?? $0).lowercased() }
    }

    /// The resolved, confined path for `raw`; `mustExist`: the item itself must exist (else `not_found`).
    /// `allowHome`: home itself is acceptable (listing it; never as the item a change moves or trashes).
    public func resolve(_ raw: String, mustExist: Bool, allowHome: Bool = false) -> Result<
        String, InputReason
    > {
        guard !raw.isEmpty, raw.count <= 1024, !raw.unicodeScalars.contains(where: Self.isControl) else {
            return .failure(.offLimits)
        }
        var path: String
        if raw == "~" {
            path = home
        } else if raw.hasPrefix("~/") {
            path = home + "/" + raw.dropFirst(2)
        } else if raw.hasPrefix("~") {
            return .failure(.offLimits)  // another user's home
        } else if raw.hasPrefix("/") {
            path = raw
        } else {
            path = home + "/" + raw
        }
        while path.count > 1 && path.hasSuffix("/") { path.removeLast() }
        guard let resolved = Self.resolveExisting(path), confined(resolved.path, allowHome: allowHome) else {
            return .failure(.offLimits)  // before existence: nothing off limits is ever probed
        }
        if mustExist && !resolved.exists { return .failure(.notFound) }
        return .success(resolved.path)
    }

    /// Whether a resolved path is inside the allowed area.
    public func confined(_ path: String, allowHome: Bool) -> Bool {
        let folded = path.lowercased()
        let root = home.lowercased()
        if folded == root { return allowHome }
        guard folded.hasPrefix(root + "/") else { return false }
        let below = path.dropFirst(home.count + 1).split(separator: "/", omittingEmptySubsequences: false)
        guard let first = below.first, first.lowercased() != "library" else { return false }
        if below.contains(where: { $0.isEmpty || $0.hasPrefix(".") }) { return false }
        return !forbidden.contains { folded == $0 || folded.hasPrefix($0 + "/") }
    }

    /// A plain new name: not empty, at most 255 characters, no `/`, no `:`, not hidden, no control characters.
    public static func validName(_ name: String) -> Bool {
        !name.isEmpty && name.count <= 255 && !name.contains("/") && !name.contains(":")
            && !name.hasPrefix(".")
            && name != "." && name != ".." && !name.unicodeScalars.contains(where: isControl)
    }

    static func isControl(_ scalar: Unicode.Scalar) -> Bool {
        scalar.value < 0x20 || scalar.value == 0x7F || (0x80...0x9F).contains(scalar.value)
            || scalar.properties.generalCategory == .format
    }

    /// realpath(3) of the deepest existing ancestor, then the missing components appended (each a valid name).
    static func resolveExisting(_ path: String) -> (path: String, exists: Bool)? {
        if let real = realpath(path) { return (real, true) }
        var parts = path.split(separator: "/", omittingEmptySubsequences: true).map(String.init)
        var missing: [String] = []
        while let last = parts.popLast() {
            missing.insert(last, at: 0)
            let parent = "/" + parts.joined(separator: "/")
            if let real = realpath(parent) {
                guard missing.allSatisfy(validName) else { return nil }
                // a dangling symbolic link as a missing component: never followed, never written through
                var built = real == "/" ? "" : real
                for name in missing {
                    built += "/" + name
                    if isLink(built) { return nil }
                }
                return (built, false)
            }
        }
        return nil
    }

    static func realpath(_ path: String) -> String? {
        guard let pointer = Darwin.realpath(path, nil) else { return nil }
        defer { free(pointer) }
        return String(cString: pointer)
    }

    static func isLink(_ path: String) -> Bool {
        var info = stat()
        return lstat(path, &info) == 0 && (info.st_mode & S_IFMT) == S_IFLNK
    }
}
