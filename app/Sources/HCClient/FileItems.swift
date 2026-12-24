import Darwin
import Foundation
import HCProtocol
import UniformTypeIdentifiers

/// file-tools security pass (2026-12-24, ADR 0079): what an item is, as the card names it and the gate binds it.
///
/// - `item`: the resolved path, its name, its kind (a symbolic link is `link`, never followed here; a Finder alias
///   file is `alias`), a folder's nested item count (capped) and `dev:inode` from lstat(2).
/// - `aliasTarget`: a Finder alias (bookmark) file's target, resolved without UI or mounting
///   (URL(resolvingAliasFileAt:options:)); the caller re-confines it.
/// - `runnable`: type-based (UTType conformance), the extension list as a backstop, any execute bit on a regular
///   file, or a default app that runs or installs things.
public enum FileItems {
    public static let insideMax = 10000

    /// Apps whose opening a file means running, installing, mounting or trusting something (ask).
    public static let riskyApps: Set<String> = [
        "com.apple.Terminal", "com.googlecode.iterm2", "com.apple.installer", "com.apple.DiskImageMounter",
        "com.apple.ScriptEditor2", "com.apple.Automator", "com.apple.AutomatorInstaller",
        "com.apple.shortcuts",
        "com.apple.shortcuts.droplet", "com.apple.keychainaccess", "com.apple.systempreferences",
        "com.apple.ProfileHelper", "com.apple.archiveutility",
    ]

    public static let runnableExtensions: Set<String> = [
        "app", "appex", "bundle", "plugin", "prefpane", "kext", "osax", "saver", "qlgenerator", "mdimporter",
        "pkg", "mpkg", "dmg", "iso", "img", "cdr", "toast", "xip", "sparseimage", "sparsebundle", "command",
        "tool",
        "sh", "bash", "zsh", "csh", "tcsh", "ksh", "fish", "py", "pl", "rb", "php", "js", "scpt", "scptd",
        "applescript", "workflow", "action", "terminal", "jar", "run", "bin", "exe", "url", "webloc",
        "inetloc",
        "fileloc", "shortcut", "cer", "crt", "p12", "pem", "keychain", "provisionprofile", "configprofile",
        "mobileconfig", "sketchplugin", "alfredworkflow", "kmmacros",
    ]

    static let runnableTypes: [UTType] =
        [
            .executable, .unixExecutable, .application, .applicationBundle, .applicationExtension, .bundle,
            .pluginBundle, .systemPreferencesPane, .script, .shellScript, .diskImage,
        ] + ["com.apple.installer-package-archive", "com.apple.installer-package"].compactMap { UTType($0) }

    static func lstatInfo(_ path: String) -> stat? {
        var info = stat()
        return lstat(path, &info) == 0 ? info : nil
    }

    public static func exists(_ path: String) -> Bool { lstatInfo(path) != nil }

    public static func isAlias(_ path: String) -> Bool {
        guard let info = lstatInfo(path), (info.st_mode & S_IFMT) == S_IFREG else { return false }
        return (try? URL(fileURLWithPath: path).resourceValues(forKeys: [.isAliasFileKey]))?.isAliasFile
            == true
    }

    /// The alias file's target path (realpath), or nil when it can't be resolved without UI or mounting.
    public static func aliasTarget(_ path: String) -> String? {
        guard
            let url = try? URL(
                resolvingAliasFileAt: URL(fileURLWithPath: path), options: [.withoutUI, .withoutMounting])
        else { return nil }
        return FileConfine.realpath(url.path)
    }

    /// The item at `path` itself (lstat: a link is the link), or nil when nothing is there.
    public static func item(_ path: String) -> FileStatItem? {
        guard let info = lstatInfo(path) else { return nil }
        let mode = info.st_mode & S_IFMT
        let url = URL(fileURLWithPath: path)
        let kind: FileStatKind
        switch mode {
        case S_IFLNK: kind = .link
        case S_IFDIR: kind = url.pathExtension.lowercased() == "app" ? .app : .folder
        case S_IFREG: kind = isAlias(path) ? .alias : .file
        default: kind = .other
        }
        let name = String(url.lastPathComponent.prefix(255))
        let inside = mode == S_IFDIR ? count(inside: path) : nil
        return FileStatItem(
            path: path, name: name.isEmpty ? "?" : name, kind: kind, inside: inside,
            id: "\(UInt64(bitPattern: Int64(info.st_dev))):\(info.st_ino)")
    }

    /// Every item below a folder (hidden ones too: they go with it), not following links, capped. Nil when
    /// the folder or any folder inside it can't be read (ADR 0081 security pass): the count is unknown, so
    /// the brain asks before trashing it.
    public static func count(inside folder: String) -> Int? {
        var failed = false
        guard
            let walk = FileManager.default.enumerator(
                at: URL(fileURLWithPath: folder), includingPropertiesForKeys: nil, options: [],
                errorHandler: { _, _ in
                    failed = true
                    return true
                })
        else { return nil }
        var n = 0
        while walk.nextObject() != nil, n < insideMax { n += 1 }
        return failed ? nil : n
    }

    public static func runnable(_ path: String, defaultApp: (URL) -> String?) -> Bool {
        let url = URL(fileURLWithPath: path)
        let ext = url.pathExtension.lowercased()
        if runnableExtensions.contains(ext) { return true }
        let type =
            (try? url.resourceValues(forKeys: [.contentTypeKey]))?.contentType
            ?? (ext.isEmpty ? nil : UTType(filenameExtension: ext))
        if let type, runnableTypes.contains(where: { type.conforms(to: $0) }) { return true }
        if let info = lstatInfo(path), (info.st_mode & S_IFMT) == S_IFREG, info.st_mode & 0o111 != 0 {
            return true
        }
        if let app = defaultApp(url), riskyApps.contains(app) { return true }
        return false
    }
}
