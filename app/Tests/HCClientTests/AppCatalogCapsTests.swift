import Foundation
import HCClient
import HCProtocol
import Testing

/// F191 steps 3 and 4 (AppCatalogBuilderTests' second half): running apps and the caps. Regular apps only;
/// installed + running is one entry; instances merge (pids ascending, at most 16); 2,000 entries sorted by
/// bundle id; scan bounds; names cut to 128 scalars; the cache follows folder dates (D10).
extension AppCatalogBuilderTests {
    @Test func regularRunningAppsCarryPids() {
        let scene = CatalogScene()
        scene.running.apps = [FakeRunningApps.regular(501, "dev.handcuffs.FixtureApp", "FixtureApp")]
        let result = scene.build()
        #expect(
            result.entries == [
                CatalogEntry(
                    bundleId: "dev.handcuffs.FixtureApp", name: "FixtureApp", pids: [501], installed: false)
            ])
    }

    @Test func accessoryAndBackgroundAppsAreNot() {
        let scene = CatalogScene()
        scene.running.apps = [
            RunningEntry(
                pid: 10, bundleID: "com.example.Menu", name: "Menu", policy: .accessory, terminated: false),
            RunningEntry(
                pid: 11, bundleID: "com.example.Daemon", name: nil, policy: .prohibited, terminated: false),
            RunningEntry(
                pid: 12, bundleID: "com.example.Gone", name: "Gone", policy: .regular, terminated: true),
            RunningEntry(pid: 13, bundleID: nil, name: "NoId", policy: .regular, terminated: false),
            RunningEntry(pid: 14, bundleID: "com evil", name: "Bad", policy: .regular, terminated: false),
            RunningEntry(
                pid: 0, bundleID: "com.example.Zero", name: "Zero", policy: .regular, terminated: false),
        ]
        #expect(scene.build().entries.isEmpty)
    }

    @Test func installedAndRunningIsOneEntry() {
        let scene = CatalogScene()
        scene.bundle("/Applications/", "Safari.app", "com.apple.Safari")
        scene.running.apps = [FakeRunningApps.regular(600, "com.apple.Safari", "Safari Running")]
        #expect(
            scene.build().entries == [
                CatalogEntry(bundleId: "com.apple.Safari", name: "Safari", pids: [600], installed: true)
            ])
    }

    @Test func twoInstancesOneEntry() {
        let scene = CatalogScene()
        scene.running.apps = [
            FakeRunningApps.regular(701, "com.example.Two", "Two"),
            FakeRunningApps.regular(700, "com.example.Two"),
        ]
        #expect(scene.build().entries.map(\.pids) == [[700, 701]])
        let many = CatalogScene()
        many.running.apps = (0..<20).reversed().map {
            FakeRunningApps.regular(Int32(800 + $0), "com.example.Many")
        }
        #expect(many.build().entries.map(\.pids) == [Array(800..<816).map(Int64.init)])
    }

    @Test func caps2500To2000SortedTruncated() {
        for (count, truncated) in [(2500, true), (2000, false)] {
            let scene = CatalogScene()
            for i in (0..<count).reversed() {  // listed in reverse: the builder sorts
                scene.bundle("/Applications/", "A\(i).app", String(format: "com.example.a%05d", i))
            }
            let result = scene.build()
            let got = ids(result)
            #expect(got.count == 2000 && result.truncated == truncated)
            #expect(
                zip(got, got.dropFirst()).allSatisfy {
                    Array($0.utf8).lexicographicallyPrecedes(Array($1.utf8))
                })
            #expect(got.first == "com.example.a00000")
        }
    }

    @Test func scanBoundTruncates() {
        let scene = CatalogScene()
        for i in 0..<5000 { scene.lister.add("/Applications/", .file("f\(i)")) }
        let result = scene.build()
        #expect(result.truncated)
        #expect(AppCatalogBuilder.maxPerDirectory == 4096 && AppCatalogBuilder.maxTotal == 20000)
        let wide = CatalogScene()
        for folder in 0..<6 {
            wide.lister.add("/Applications/", .dir("F\(folder)"))
            for i in 0..<3500 { wide.lister.add("/Applications/F\(folder)/", .file("x\(i)")) }
        }
        let bounded = wide.build()
        #expect(bounded.truncated)
        #expect(bounded.scanned == 20000)  // 21,006 entries exist; the listing stops at the total bound
    }

    @Test func longNameCutTo128Scalars() throws {
        let scene = CatalogScene()
        scene.bundle(
            "/Applications/", "Long.app", "com.example.Long", display: String(repeating: "n", count: 300))
        scene.bundle(
            "/Applications/", "Astral.app", "com.example.Astral", display: String(repeating: "😀", count: 130))
        scene.running.apps = [
            FakeRunningApps.regular(5, "com.example.Run", String(repeating: "r", count: 200))
        ]
        let result = scene.build()
        #expect(entry(result, "com.example.Long")?.name?.unicodeScalars.count == 128)
        #expect(entry(result, "com.example.Astral")?.name == String(repeating: "😀", count: 128))
        #expect(entry(result, "com.example.Run")?.name?.unicodeScalars.count == 128)
        let message = HCMessage.appsResult(
            tsNs: 1, agent: "agt_cli",
            body: AppsResultBody(
                replyTo: "msg_0060apps", status: .listed, reason: nil, truncated: false,
                apps: result.entries))
        let line = try message.encodeCanonical()
        #expect(try HCMessage.decode(line: line) == message)  // the schema validator accepts 128 scalars
    }

    @Test func cachedWhileFoldersUnchanged() {
        let scene = CatalogScene()
        scene.bundle("/Applications/", "One.app", "com.example.One")
        let builder = scene.builder()
        #expect(builder.build().entries.count == 1)
        let reads = scene.reader.reads
        scene.running.apps = [FakeRunningApps.regular(9, "com.example.Live")]
        #expect(builder.build().entries.count == 2)  // the running part is never cached
        #expect(scene.reader.reads == reads)  // the installed part came from the cache
        scene.bundle("/Applications/", "Two.app", "com.example.Two")
        scene.lister.modified["/Applications/"] = 2  // the folder changed: rescan
        #expect(builder.build().entries.count == 3)
        #expect(scene.reader.reads > reads)
    }
}
