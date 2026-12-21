import Foundation
import HCClient
import HCProtocol
import Testing

/// F191 steps 1, 3 and 4 (docs/sprints/F191.md § 7, Rev 1 R1/R10/R11): the catalog from fake folders, bundle
/// files and running apps. Only real bundles at depth ≤ 1 under the four roots (current user's home only), no
/// symlinks except Apple's Safari cryptex link; regular running apps carry their pids; caps and order.
@Suite struct AppCatalogBuilderTests {
    static let cryptex = AppLocation.cryptexRoot

    func ids(_ result: AppCatalogBuilder.Result) -> [String] { result.entries.map(\.bundleId) }

    func entry(_ result: AppCatalogBuilder.Result, _ id: String) -> CatalogEntry? {
        result.entries.first { $0.bundleId == id }
    }

    @Test func listsTopLevelNestedAndUserApplications() {
        let scene = CatalogScene()
        scene.bundle("/Applications/", "Google Chrome.app", "com.google.Chrome")
        scene.bundle("/Applications/", "Safari.app", "com.apple.Safari")
        scene.lister.add("/Applications/", .dir("Utilities"))
        scene.bundle("/Applications/Utilities/", "Terminal.app", "com.apple.Terminal")
        scene.lister.add("/Users/me/Applications/", .dir("Chrome Apps.localized"))
        scene.bundle(
            "/Users/me/Applications/Chrome Apps.localized/", "YouTube.app", "com.google.Chrome.app.agimnkij")
        let result = scene.build()
        #expect(
            ids(result) == [
                "com.apple.Safari", "com.apple.Terminal", "com.google.Chrome",
                "com.google.Chrome.app.agimnkij",
            ])
        #expect(entry(result, "com.google.Chrome")?.name == "Google Chrome")
        #expect(entry(result, "com.google.Chrome.app.agimnkij")?.name == "YouTube")
        #expect(result.entries.allSatisfy { $0.installed && $0.pids.isEmpty })
        #expect(result.truncated == false)
    }

    @Test func skipsThreeLevelsDeep() {
        let scene = CatalogScene()
        scene.lister.add("/Applications/", .dir("A"))
        scene.lister.add("/Applications/A/", .dir("B"))
        scene.bundle("/Applications/A/B/", "Deep.app", "com.example.Deep")
        scene.bundle("/Applications/", "Xcode.app", "com.apple.dt.Xcode")
        scene.bundle("/Applications/Xcode.app/Contents/Applications/", "X.app", "com.example.Inner")
        let result = scene.build()
        #expect(ids(result) == ["com.apple.dt.Xcode"])
        #expect(!scene.lister.listed.contains("/Applications/A/B/"))
        #expect(!scene.lister.listed.contains { $0.hasPrefix("/Applications/Xcode.app") })
    }

    @Test func skipsAnotherUsersApplications() {
        let scene = CatalogScene()
        scene.lister.folders["/Users/other/Applications/"] = []
        scene.bundle("/Users/other/Applications/", "X.app", "com.example.Other")
        #expect(scene.build().entries.isEmpty)
        #expect(!scene.lister.listed.contains("/Users/other/Applications/"))
        var homeless = CatalogScene()
        homeless.home = nil
        homeless.bundle("/Users/me/Applications/", "Mine.app", "com.example.Mine")
        #expect(homeless.build().entries.isEmpty)  // no home: the fourth root is dropped
    }

    @Test func skipsSymlinks() {
        let scene = CatalogScene()
        scene.lister.add(
            "/Applications/", .link("Linked.app", to: "/Applications/Real/Linked.app", owner: 501))
        scene.lister.add("/Applications/", .link("Out.app", to: "/Users/me/Evil.app"))
        scene.lister.add("/Applications/", .link("Folder", to: "/tmp/Folder"))
        scene.bundle("/Applications/Folder/", "InFolder.app", "com.example.InFolder")
        scene.reader.bundles["/Applications/Real/Linked.app"] = .app("com.example.Linked")
        scene.reader.bundles["/Users/me/Evil.app"] = .app("com.example.Evil")
        scene.lister.links["/Users/me/Applications"] = "/tmp/elsewhere"
        scene.bundle("/Users/me/Applications/", "Mine.app", "com.example.Mine")
        #expect(scene.build().entries.isEmpty)
    }

    @Test func cryptexLinkedSafari() {
        let scene = CatalogScene()
        scene.lister.add("/Applications/", .link("Safari.app", to: Self.cryptex + "Safari.app"))
        scene.reader.bundles[Self.cryptex + "Safari.app"] = .app("com.apple.Safari")
        scene.reader.bundles["/Applications/Safari.app"] = FakeBundle(plist: .missing, displayName: "Safari")
        let result = scene.build()
        #expect(ids(result) == ["com.apple.Safari"])
        // The name comes from /Applications/Safari.app, the link's own path.
        #expect(entry(result, "com.apple.Safari")?.name == "Safari")
        #expect(entry(result, "com.apple.Safari")?.installed == true)
    }

    // One explicitly typed table: an inline tuple literal inside @Test(arguments:) is too slow to type-check.
    static let cryptexSafari: String = cryptex + "Safari.app"
    static let refusals: [(String, String, String, UInt32)] = [
        ("/Applications/", "Safari.app", cryptexSafari, 501),  // not root-owned
        ("/Applications/", "Safari.app", "/Users/me/Evil.app", 0),
        ("/Applications/", "Safari.app", "/Applications/Other.app", 0),
        ("/Applications/", "Safari.app", cryptex + "Sub/Safari.app", 0),  // depth 1
        ("/Applications/", "Safari.app", cryptex + "Other.app", 0),  // name mismatch
        ("/System/Applications/", "Safari.app", cryptexSafari, 0),
        ("/System/Library/CoreServices/", "Safari.app", cryptexSafari, 0),
        ("/Users/me/Applications/", "Safari.app", cryptexSafari, 0),
        ("/Applications/Utilities/", "Safari.app", cryptexSafari, 0),
    ]

    @Test(arguments: refusals)
    func cryptexLinkRefusals(folder: String, name: String, resolved: String, owner: UInt32) {
        let scene = CatalogScene()
        if folder == "/Applications/Utilities/" { scene.lister.add("/Applications/", .dir("Utilities")) }
        scene.lister.add(folder, .link(name, to: resolved, owner: owner))
        scene.reader.bundles[resolved] = .app("com.apple.Safari")
        #expect(scene.build().entries.isEmpty, "\(folder)\(name) → \(resolved) owner \(owner)")
    }

    @Test func skipsFakeBundles() {
        let scene = CatalogScene()
        let cases: [(String, FakeBundle)] = [
            ("NoPlist.app", FakeBundle(plist: .missing)),
            (
                "Array.app",
                FakeBundle(
                    plist: .data(
                        try! PropertyListSerialization.data(
                            fromPropertyList: ["a"], format: .xml, options: 0)))
            ),
            ("Garbage.app", FakeBundle(plist: .data(Data("not a plist".utf8)))),
            ("Huge.app", FakeBundle(plist: .data(Self.hugePlist()))),
            ("NoExe.app", .plist(["CFBundleIdentifier": "com.example.NoExe"])),
            (
                "SlashExe.app",
                .plist(["CFBundleIdentifier": "com.example.Slash", "CFBundleExecutable": "../x"])
            ),
            ("NoId.app", .plist(["CFBundleExecutable": "App"])),
            ("Evil.app", .app("com.evil/x")), ("Space.app", .app("com evil")),
            ("Long.app", .app(String(repeating: "a", count: 256))), ("Accent.app", .app("com.é")),
            ("NumberId.app", .plist(["CFBundleIdentifier": 7, "CFBundleExecutable": "App"])),
            (
                "ContentsLink.app",
                {
                    var b = FakeBundle.app("com.example.CL")
                    b.contentsIsDirectory = false
                    return b
                }()
            ),
            ("PlistLink.app", FakeBundle(plist: .link)), ("Fifo.app", FakeBundle(plist: .notRegular)),
        ]
        for (name, bundle) in cases {
            scene.lister.add("/Applications/", .dir(name))
            scene.reader.bundles["/Applications/" + name] = bundle
        }
        var missing = FakeBundle.app("com.example.ExeMissing")
        missing.executableRegular = false
        scene.lister.add("/Applications/", .dir("ExeMissing.app"))
        scene.reader.bundles["/Applications/ExeMissing.app"] = missing
        scene.bundle("/Applications/", "Good.app", "com.example.Good")
        #expect(ids(scene.build()) == ["com.example.Good"])
    }

    /// A valid plist dictionary just over 1 MiB (so only the size cap refuses it).
    static func hugePlist() -> Data {
        let dict: [String: Any] = [
            "CFBundleIdentifier": "com.example.Huge", "CFBundleExecutable": "App",
            "Padding": String(repeating: "x", count: 1 << 20),
        ]
        return try! PropertyListSerialization.data(fromPropertyList: dict, format: .binary, options: 0)
    }

    @Test func skipsHiddenAndAppNestedFolders() {
        let scene = CatalogScene()
        scene.bundle("/Applications/", ".hidden.app", "com.example.Dot")
        scene.lister.add("/Applications/", .dir("Flagged.app", hidden: true))
        scene.reader.bundles["/Applications/Flagged.app"] = .app("com.example.Flagged")
        scene.lister.add("/Applications/", .dir("Foo.app"))  // used as a folder: no Info.plist, never entered
        scene.bundle("/Applications/Foo.app/", "Inner.app", "com.example.Inner")
        scene.lister.add("/Applications/", .dir("Foo.bundle", package: true))
        scene.bundle("/Applications/Foo.bundle/", "X.app", "com.example.Package")
        scene.lister.add("/Applications/", .dir(".Hidden"))
        scene.bundle("/Applications/.Hidden/", "Y.app", "com.example.HiddenFolder")
        scene.lister.add("/Applications/", .dir("Secret", hidden: true))
        scene.bundle("/Applications/Secret/", "Z.app", "com.example.Flag")
        #expect(scene.build().entries.isEmpty)
    }

    @Test func displayNameFallsBackToNil() {
        let scene = CatalogScene()
        scene.lister.add("/Applications/", .dir("Plain.app"))
        scene.reader.bundles["/Applications/Plain.app"] = .app(
            "com.example.Plain", name: "/Applications/Plain.app")
        scene.lister.add("/Applications/", .dir("Empty.app"))
        scene.reader.bundles["/Applications/Empty.app"] = .app("com.example.Empty", name: "")
        let result = scene.build()
        #expect(result.entries.map(\.name) == [nil, nil])
    }

    @Test func installedNamePrecedenceFollowsRootOrder() {
        let scene = CatalogScene()
        scene.bundle("/Users/me/Applications/", "Dup.app", "com.example.Dup", display: "Mine")
        scene.bundle("/Applications/", "Dup.app", "com.example.Dup", display: "System")
        scene.running.apps = [FakeRunningApps.regular(900, "com.example.Dup", "Running")]
        #expect(scene.build().entries.map(\.name) == ["System"])
    }
}
