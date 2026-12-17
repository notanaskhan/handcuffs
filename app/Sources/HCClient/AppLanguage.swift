import Foundation
import HCReach
import Security

/// When a preferences file last changed, as far as the client can tell (F179 R1).
public enum FileTime: Sendable, Equatable {
    /// The file isn't there: no override from it.
    case missing
    /// It exists but couldn't be stat'ed: nothing can be known about it.
    case unreadable
    case modified(Date)
}

/// The read-only facts the language resolution needs (F179 (b)). Real: `RealLanguageFacts`; tests: fakes.
public protocol LanguageFacts: Sendable {
    /// The bundle's localizations (`Bundle.localizations`), nil when the bundle can't be read.
    func localizations(bundlePath: String) -> [String]?
    /// `Bundle.developmentLocalization` (CFBundleDevelopmentRegion), nil when unknown.
    func developmentRegion(bundlePath: String) -> String?
    /// The app's own `AppleLanguages` (System Settings → per-app language), read from the app's domain only,
    /// with no global fallback; nil when it isn't a list of strings.
    func appPreferences(bundleID: String) -> [String]?
    /// The global `AppleLanguages`; nil when it isn't a list of strings.
    func globalPreferences() -> [String]?
    /// Whether the app is sandboxed (`com.apple.security.app-sandbox` in its signed entitlements); nil when
    /// that can't be read.
    func sandboxed(bundlePath: String) -> Bool?
    /// True when `path` is a directory (the self-localizing framework markers).
    func isDirectory(_ path: String) -> Bool
    /// Modification times of every preferences file that can set the app's language: the app's own plist
    /// (and its sandbox container copy) and the global one.
    func prefsModified(bundleID: String) -> [FileTime]
}

/// The target app's own UI language (F179 (b), ADR 0031), reported in every reachable observation.
///
/// An app reads its language once, at launch, so a preference changed afterwards says nothing about what the
/// running app shows: any preferences file newer than the app's launch, or one that can't be stat'ed, or an
/// unknown launch date, reports nil until the app relaunches. Electron apps localize themselves (their bundle
/// lists Chromium's languages): nil; so do the other frameworks detectable from the bundle (`ownLanguage`:
/// Java/JetBrains, Qt, Flutter, CEF). Residual: any other toolkit that picks its own language reports its
/// bundle's resolution (ADR 0031). The preference list is the app's own domain when it holds a list; else,
/// only for an app known **not** to be sandboxed, the global one. A sandboxed app (or one whose entitlements
/// can't be read) keeps its per-app language in its container, which may be unreadable here, so without its
/// own domain it reports nil (security review MEDIUM 2). Otherwise the bundle's localizations (minus `Base`, else its
/// development region) are matched against the explicit preference list with
/// `Bundle.preferredLocalizations(from:forPreferences:)` (macOS 10.0+,
/// https://developer.apple.com/documentation/foundation/bundle/preferredlocalizations(from:forpreferences:)).
/// That API uses *this* process's languages when given nil, which would be the Mac's, so the list is always
/// passed and never optional here (guardrail). nil means "unknown": the brain treats it as non-English.
public enum AppLanguage {
    public static let maxLength = 35
    public typealias Preferred = @Sendable ([String], [String]) -> [String]
    public static let systemPreferred: Preferred = { localizations, preferences in
        Bundle.preferredLocalizations(from: localizations, forPreferences: preferences)
    }

    /// Bundle-relative directories of frameworks that choose their own UI language: the JetBrains runtime,
    /// a Java app's runtime, Qt, Flutter, the Chromium Embedded Framework.
    public static let ownLanguage = [
        "/Contents/jbr", "/Contents/Java", "/Contents/runtime/Contents/Home",
        "/Contents/Frameworks/QtCore.framework", "/Contents/Frameworks/FlutterMacOS.framework",
        "/Contents/Frameworks/Chromium Embedded Framework.framework",
    ]

    public static func resolve(
        app: RunningApp, electron: Bool, facts: some LanguageFacts, preferred: Preferred = systemPreferred
    ) -> String? {
        guard !electron, let path = app.bundlePath, let bundleID = app.bundleID, let launched = app.launchDate
        else { return nil }
        if ownLanguage.contains(where: { facts.isDirectory(path + $0) }) { return nil }
        for time in facts.prefsModified(bundleID: bundleID) {
            switch time {
            case .missing: continue
            case .unreadable: return nil
            case .modified(let date): if date > launched { return nil }
            }
        }
        guard let all = facts.localizations(bundlePath: path) else { return nil }
        var localizations = all.filter { $0.caseInsensitiveCompare("Base") != .orderedSame }
        if localizations.isEmpty, let region = facts.developmentRegion(bundlePath: path) {
            localizations = [region]
        }
        guard !localizations.isEmpty, let preferences = preferenceList(facts, bundleID: bundleID, path: path),
            let first = preferred(localizations, preferences).first
        else { return nil }
        return valid(first) ? first : nil
    }

    /// The app's own non-empty list; else the global one, only when the app is known not to be sandboxed.
    static func preferenceList(_ facts: some LanguageFacts, bundleID: String, path: String) -> [String]? {
        if let own = facts.appPreferences(bundleID: bundleID), !own.isEmpty { return own }
        guard facts.sandboxed(bundlePath: path) == false, let global = facts.globalPreferences(),
            !global.isEmpty
        else { return nil }
        return global
    }

    /// The same shape the brain accepts (hc/core/language.py): 2–8 letters, up to four `-`/`_` subtags.
    static func valid(_ code: String) -> Bool {
        guard code.count <= maxLength, code.caseInsensitiveCompare("Base") != .orderedSame else {
            return false
        }
        let parts = code.split(separator: /[-_]/, omittingEmptySubsequences: false)
        guard let head = parts.first, (2...8).contains(head.count), head.allSatisfy(\.isASCIILetterish),
            parts.count <= 5
        else { return false }
        return parts.dropFirst().allSatisfy { (1...8).contains($0.count) && $0.allSatisfy(\.isASCIIAlnum) }
    }
}

extension Character {
    fileprivate var isASCIILetterish: Bool { isASCII && isLetter }
    fileprivate var isASCIIAlnum: Bool { isASCII && (isLetter || isNumber) }
}

/// The real facts: `Bundle(path:)`, `CFPreferencesCopyAppValue`, and `stat` of the preferences files.
/// Read-only. Docs checked 2026-12-17 (macOS 27.2 SDK): https://developer.apple.com/documentation/foundation/bundle,
/// https://developer.apple.com/documentation/corefoundation/cfpreferencescopyappvalue(_:_:).
/// Since macOS 14 another app's `~/Library/Containers/<id>` is protected by App Data TCC; the stat of the
/// container copy is checked for a prompt in batch B (docs/sprints/F179.md S2). If it prompts, drop it and
/// report sandboxed apps as nil (ADR 0031).
public struct RealLanguageFacts: LanguageFacts {
    public init() {}

    /// The `.lproj` folders in `Contents/Resources` plus `CFBundleLocalizations` from Info.plist (what
    /// `Bundle.localizations` reports), read as files: no bundle object is created for another app, so no code
    /// can be loaded by path (the app-wide runtime-name guardrail bans `Bundle(path:`).
    public func localizations(bundlePath: String) -> [String]? {
        let resources = bundlePath + "/Contents/Resources"
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: resources) else { return nil }
        var found = names.filter { $0.hasSuffix(".lproj") }.map { String($0.dropLast(".lproj".count)) }
        if let listed = Self.info(bundlePath)?["CFBundleLocalizations"] as? [String] { found += listed }
        return Array(Set(found)).sorted()
    }

    public func developmentRegion(bundlePath: String) -> String? {
        Self.info(bundlePath)?["CFBundleDevelopmentRegion"] as? String
    }

    /// Info.plist, at most 1 MiB, as a dictionary; nil when unreadable.
    static func info(_ bundlePath: String) -> [String: Any]? {
        let url = URL(fileURLWithPath: bundlePath + "/Contents/Info.plist")
        guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? handle.close() }
        guard let data = try? handle.read(upToCount: 1 << 20), data.count < 1 << 20 else { return nil }
        return (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any]
    }

    /// `CFPreferencesCopyValue` on exactly one domain for the current user (unlike `CopyAppValue`, it never
    /// falls back to the global domain): https://developer.apple.com/documentation/corefoundation/cfpreferencescopyvalue(_:_:_:_:)
    public func appPreferences(bundleID: String) -> [String]? {
        CFPreferencesCopyValue(
            "AppleLanguages" as CFString, bundleID as CFString, kCFPreferencesCurrentUser,
            kCFPreferencesAnyHost)
            as? [String]
    }

    public func globalPreferences() -> [String]? {
        CFPreferencesCopyValue(
            "AppleLanguages" as CFString, kCFPreferencesAnyApplication, kCFPreferencesCurrentUser,
            kCFPreferencesAnyHost) as? [String]
    }

    /// The signed entitlements on disk (`SecStaticCodeCreateWithPath` + `SecCodeCopySigningInformation` with
    /// `kSecCSRequirementInformation`, whose result holds `kSecCodeInfoEntitlementsDict`; macOS 10.5+/10.0+).
    /// Reads the bundle's code signature only: no TCC prompt, nothing is loaded or run, the signature is not
    /// validated (the app's own claim; a missing or unreadable one is nil, which counts as sandboxed).
    /// https://developer.apple.com/documentation/security/seccodecopysigninginformation(_:_:_:),
    /// https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.app-sandbox
    public func sandboxed(bundlePath: String) -> Bool? {
        var code: SecStaticCode?
        guard
            SecStaticCodeCreateWithPath(URL(fileURLWithPath: bundlePath) as CFURL, [], &code)
                == errSecSuccess,
            let code
        else { return nil }
        var info: CFDictionary?
        let flags = SecCSFlags(rawValue: kSecCSRequirementInformation)
        guard SecCodeCopySigningInformation(code, flags, &info) == errSecSuccess,
            let dict = info as? [String: Any]
        else { return nil }
        guard let entitlements = dict[kSecCodeInfoEntitlementsDict as String] as? [String: Any] else {
            return false  // signed with no entitlements: not sandboxed
        }
        return (entitlements["com.apple.security.app-sandbox"] as? Bool) == true
    }

    public func isDirectory(_ path: String) -> Bool {
        RealBundleFS().isDirectory(path)
    }

    public func prefsModified(bundleID: String) -> [FileTime] {
        let home = NSHomeDirectory()
        let paths = [
            "\(home)/Library/Preferences/\(bundleID).plist",
            "\(home)/Library/Containers/\(bundleID)/Data/Library/Preferences/\(bundleID).plist",
            "\(home)/Library/Preferences/.GlobalPreferences.plist",
        ]
        return paths.map(Self.time)
    }

    public static func time(_ path: String) -> FileTime {
        var info = stat()
        guard lstat(path, &info) == 0 else {
            return errno == ENOENT || errno == ENOTDIR ? .missing : .unreadable
        }
        let spec = info.st_mtimespec
        return .modified(Date(timeIntervalSince1970: Double(spec.tv_sec) + Double(spec.tv_nsec) / 1e9))
    }
}
