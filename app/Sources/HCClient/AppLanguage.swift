import Foundation
import HCReach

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
    /// The app's own `AppleLanguages` (System Settings → per-app language), else the global one; nil when
    /// neither is a non-empty list of strings.
    func preferences(bundleID: String) -> [String]?
    /// Modification times of every preferences file that can set the app's language: the app's own plist
    /// (and its sandbox container copy) and the global one.
    func prefsModified(bundleID: String) -> [FileTime]
}

/// The target app's own UI language (F179 (b), ADR 0031), reported in every reachable observation.
///
/// An app reads its language once, at launch, so a preference changed afterwards says nothing about what the
/// running app shows: any preferences file newer than the app's launch, or one that can't be stat'ed, or an
/// unknown launch date, reports nil until the app relaunches. Electron apps localize themselves (their bundle
/// lists Chromium's languages): nil. Otherwise the bundle's localizations (minus `Base`, else its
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

    public static func resolve(
        app: RunningApp, electron: Bool, facts: some LanguageFacts, preferred: Preferred = systemPreferred
    ) -> String? {
        guard !electron, let path = app.bundlePath, let bundleID = app.bundleID, let launched = app.launchDate
        else { return nil }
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
        guard !localizations.isEmpty, let preferences = facts.preferences(bundleID: bundleID),
            !preferences.isEmpty, let first = preferred(localizations, preferences).first
        else { return nil }
        return valid(first) ? first : nil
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

    public func preferences(bundleID: String) -> [String]? {
        let key = "AppleLanguages" as CFString
        for domain in [bundleID as CFString, kCFPreferencesAnyApplication] {
            if let list = CFPreferencesCopyAppValue(key, domain) as? [String], !list.isEmpty { return list }
        }
        return nil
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
