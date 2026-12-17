import Foundation
import HCClient
import HCReach
import Testing

/// F179 (b), docs/sprints/F179.md § 5 row 3 and R1: the target app's own language, from its bundle and the
/// explicit preference list; anything unknown (including a preference changed after the app launched) is nil.
@Suite struct AppLanguageTests {
    static let launched = Date(timeIntervalSince1970: 1_800_000_000)

    final class Facts: LanguageFacts, @unchecked Sendable {
        var localizations: [String]? = ["de"]
        var region: String? = "en"
        /// The global `AppleLanguages`.
        var preferences: [String]? = ["en", "de"]
        /// The app's own domain (per-app language), read with no global fallback.
        var appPreferences: [String]?
        var sandboxed: Bool? = false
        var directories: Set<String> = []
        var times: [FileTime] = [.missing, .missing, .modified(launched.addingTimeInterval(-60))]
        private(set) var calls = 0

        func localizations(bundlePath: String) -> [String]? {
            calls += 1
            return localizations
        }

        func developmentRegion(bundlePath: String) -> String? { region }
        func appPreferences(bundleID: String) -> [String]? { appPreferences }
        func globalPreferences() -> [String]? { preferences }
        func sandboxed(bundlePath: String) -> Bool? { sandboxed }
        func isDirectory(_ path: String) -> Bool { directories.contains(path) }
        func prefsModified(bundleID: String) -> [FileTime] { times }
    }

    // Security review MEDIUM 2: a sandboxed app's per-app language may live where we can't read it, so the
    // global list is no evidence for it.

    @Test func aSandboxedAppNeedsItsOwnDomainPositivelyRead() {
        for sandboxed: Bool? in [true, nil] {
            let facts = Facts()
            facts.sandboxed = sandboxed
            #expect(
                Self.resolve(facts) == nil, "global fallback for sandboxed=\(String(describing: sandboxed))")
            facts.appPreferences = ["de"]
            facts.localizations = ["en", "de"]
            #expect(Self.resolve(facts) == "de")
        }
    }

    @Test func theAppsOwnDomainWinsOverTheGlobalList() {
        let facts = Facts()
        facts.localizations = ["en", "de"]
        facts.preferences = ["en"]
        facts.appPreferences = ["de"]
        #expect(Self.resolve(facts) == "de")
        facts.appPreferences = []
        #expect(Self.resolve(facts) == "en")  // not sandboxed: an empty own domain falls back to global
    }

    @Test(arguments: [
        "/Applications/Sample.app/Contents/jbr", "/Applications/Sample.app/Contents/Java",
        "/Applications/Sample.app/Contents/runtime/Contents/Home",
        "/Applications/Sample.app/Contents/Frameworks/QtCore.framework",
        "/Applications/Sample.app/Contents/Frameworks/FlutterMacOS.framework",
        "/Applications/Sample.app/Contents/Frameworks/Chromium Embedded Framework.framework",
    ])
    func appsThatPickTheirOwnLanguageAreNil(marker: String) {
        let facts = Facts()
        facts.directories = [marker]
        #expect(Self.resolve(facts) == nil)
    }

    static func app(launch: Date? = launched, path: String? = "/Applications/Sample.app") -> RunningApp {
        RunningApp(
            pid: 42, bundleID: "com.example.Sample", name: "Sample", launchDate: launch, bundlePath: path)
    }

    static func resolve(_ facts: Facts, app: RunningApp = app(), electron: Bool = false) -> String? {
        AppLanguage.resolve(app: app, electron: electron, facts: facts)
    }

    @Test func aGermanOnlyBundleWithEnglishFirstPreferencesIsGerman() {
        #expect(Self.resolve(Facts()) == "de")
    }

    @Test func baseIsIgnoredAndTheUsersOrderDecides() {
        let facts = Facts()
        facts.localizations = ["Base", "en", "de"]
        facts.preferences = ["de-CH", "en"]
        #expect(Self.resolve(facts) == "de")
    }

    @Test func onlyBaseFallsBackToTheDevelopmentRegion() {
        let facts = Facts()
        facts.localizations = ["Base"]
        facts.region = "fr"
        facts.preferences = ["en", "fr"]
        #expect(Self.resolve(facts) == "fr")
    }

    @Test func anUnreadableBundleOrNoPreferencesIsNil() {
        let unreadable = Facts()
        unreadable.localizations = nil
        #expect(Self.resolve(unreadable) == nil)
        for preferences: [String]? in [nil, []] {
            let facts = Facts()
            facts.preferences = preferences
            #expect(Self.resolve(facts) == nil)
        }
    }

    @Test func thePreferenceListIsAlwaysPassedExplicitly() {
        final class Seen: @unchecked Sendable { var preferences: [[String]] = [] }
        let seen = Seen()
        let result = AppLanguage.resolve(
            app: Self.app(), electron: false, facts: Facts(),
            preferred: { localizations, preferences in
                seen.preferences.append(preferences)
                return AppLanguage.systemPreferred(localizations, preferences)
            })
        #expect(result == "de" && seen.preferences == [["en", "de"]])
    }

    @Test func electronAppsAreNilWithoutReadingAnything() {
        let facts = Facts()
        #expect(Self.resolve(facts, electron: true) == nil && facts.calls == 0)
    }

    // R1: a language change takes effect only at relaunch.

    @Test func aPreferenceChangedAfterLaunchIsNil() {
        let later = Self.launched.addingTimeInterval(1)
        for times: [FileTime] in [
            [.modified(later), .missing, .missing],  // the app's own plist
            [.missing, .missing, .modified(later)],  // the global one
            [.missing, .unreadable, .missing],  // a stat error
        ] {
            let facts = Facts()
            facts.times = times
            #expect(Self.resolve(facts) == nil, "\(times)")
        }
    }

    @Test func preferencesFromBeforeLaunchResolve() {
        let earlier = Self.launched.addingTimeInterval(-3600)
        let facts = Facts()
        facts.times = [.modified(earlier), .missing, .modified(earlier)]
        #expect(Self.resolve(facts) == "de")
        facts.times = [.missing, .missing, .modified(earlier)]
        #expect(Self.resolve(facts) == "de")
    }

    @Test func anUnknownLaunchDateOrBundlePathIsNil() {
        #expect(Self.resolve(Facts(), app: Self.app(launch: nil)) == nil)
        #expect(Self.resolve(Facts(), app: Self.app(path: nil)) == nil)
    }

    @Test func malformedOrLongResultsAreNil() {
        for bad in [String(repeating: "a", count: 40), "d", "de-", "de\u{7}", "de--x", "1de"] {
            let facts = Facts()
            facts.localizations = [bad]
            #expect(
                AppLanguage.resolve(app: Self.app(), electron: false, facts: facts, preferred: { l, _ in l })
                    == nil,
                "\(bad)")
        }
    }

    @Test func theRealFactsReadLprojFoldersAndInfoPlistAsFiles() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(
            "f179-lang-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: root) }
        let resources = root.appendingPathComponent("Sample.app/Contents/Resources")
        for name in ["de.lproj", "Base.lproj", "fr.lproj", "icon.icns"] {
            try FileManager.default.createDirectory(
                at: resources.appendingPathComponent(name), withIntermediateDirectories: true)
        }
        let info: [String: Any] = ["CFBundleDevelopmentRegion": "fr", "CFBundleLocalizations": ["it"]]
        try PropertyListSerialization.data(fromPropertyList: info, format: .xml, options: 0)
            .write(to: root.appendingPathComponent("Sample.app/Contents/Info.plist"))
        let facts = RealLanguageFacts()
        let path = root.appendingPathComponent("Sample.app").path
        #expect(facts.localizations(bundlePath: path) == ["Base", "de", "fr", "it"])
        #expect(facts.developmentRegion(bundlePath: path) == "fr")
        #expect(facts.localizations(bundlePath: root.appendingPathComponent("Missing.app").path) == nil)
    }

    @Test func theRealFactsReportAMissingFileAsMissing() {
        #expect(RealLanguageFacts.time("/nonexistent-f179/none.plist") == .missing)
    }
}
