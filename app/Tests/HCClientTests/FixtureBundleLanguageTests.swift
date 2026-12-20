import Foundation
import HCClient
import HCReach
import Testing

/// Batch B sitting 3: FixtureApp's language read nil (its bundle declared no localization), so with Sends/Spends
/// off the label stage failed closed (`label.unknown`) on every press. The fixture bundle must declare English,
/// and it must read "en" through the same F179 reader the client uses (`RealLanguageFacts`), laid out exactly as
/// `Support/make-fixture-app.sh` lays it out. The label stage's fail-closed rule is not touched here.
@Suite struct FixtureBundleLanguageTests {
    static let support = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Support")

    /// The bundle facts come from the real file reader; preferences and sandboxing are pinned so the test
    /// doesn't depend on this Mac's settings.
    struct BundleFacts: LanguageFacts {
        let preferences: [String]
        func localizations(bundlePath: String) -> [String]? {
            RealLanguageFacts().localizations(bundlePath: bundlePath)
        }
        func developmentRegion(bundlePath: String) -> String? {
            RealLanguageFacts().developmentRegion(bundlePath: bundlePath)
        }
        func appPreferences(bundleID: String) -> [String]? { nil }
        func globalPreferences() -> [String]? { preferences }
        func sandboxed(bundlePath: String) -> Bool? { false }
        func isDirectory(_ path: String) -> Bool { false }
        func prefsModified(bundleID: String) -> [FileTime] { [.missing] }
    }

    /// A copy of the bundle as make-fixture-app.sh builds it: Info.plist plus the SwiftPM resource bundle.
    static func makeBundle() throws -> URL {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("hc-fixture-lang-\(UUID().uuidString)/FixtureApp.app")
        let resources = root.appendingPathComponent("Contents/Resources/handcuffs_FixtureApp.bundle")
        try FileManager.default.createDirectory(at: resources, withIntermediateDirectories: true)
        try FileManager.default.copyItem(
            at: support.appendingPathComponent("FixtureApp-Info.plist"),
            to: root.appendingPathComponent("Contents/Info.plist"))
        return root
    }

    @Test(arguments: [["en-US"], ["en"], ["en-GB", "de"]])
    func theFixtureAppBundleReadsEnglish(preferences: [String]) throws {
        let bundle = try Self.makeBundle()
        defer { try? FileManager.default.removeItem(at: bundle.deletingLastPathComponent()) }
        let app = RunningApp(
            pid: 42, bundleID: "dev.hcfixture.FixtureApp", name: "FixtureApp",
            launchDate: Date(), bundlePath: bundle.path)
        let language = AppLanguage.resolve(
            app: app, electron: false, facts: BundleFacts(preferences: preferences))
        #expect(language == "en", "FixtureApp's language must read en, got \(String(describing: language))")
    }

    @Test func theFixtureAppPlistDeclaresEnglish() throws {
        let data = try Data(contentsOf: Self.support.appendingPathComponent("FixtureApp-Info.plist"))
        let plist = try #require(
            try PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any])
        #expect(plist["CFBundleDevelopmentRegion"] as? String == "en")
        #expect(plist["CFBundleLocalizations"] as? [String] == ["en"])
    }
}
