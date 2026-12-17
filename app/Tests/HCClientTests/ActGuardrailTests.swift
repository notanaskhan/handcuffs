import Foundation
import Testing

/// F049 guardrails (contract § 6 G2-G4, Rev 3 W1 (c)/(d)): the real posting, writing, layout and launch
/// backends are built only by the client wiring, never in tests; effects happen only in the executor; the
/// harness-only launch override exists only under its compile flag.
struct ActGuardrailTests {
    static var sources: URL { ClientPaths.app.appendingPathComponent("Sources") }
    static var tests: URL { ClientPaths.app.appendingPathComponent("Tests") }
    static let wiring: Set<String> = ["HCClient/ClientApp.swift", "HCClient/ActWiring.swift"]

    static func hits(_ token: String, _ files: [SourceFile], keepStrings: Bool = false) -> Set<String> {
        Set(files.filter { SwiftSource.code($0.text, keepStrings: keepStrings).contains(token) }.map(\.path))
    }

    /// G2: real backends are built in the wiring only (plus the existing crash-replay/manual tools).
    @Test func realBackendsAreBuiltOnlyInTheWiring() throws {
        let files = try SwiftSource.files(under: Self.sources)
        for token in ["Real" + "KeyLayoutSource(", "Real" + "AXEditBackend(", "Launch" + "Trust.open("] {
            #expect(Self.hits(token, files).isSubset(of: Self.wiring), "\(token)")
        }
        #expect(Self.hits("Real" + "EventSink(", files).isSubset(of: ["HCClient/ClientApp.swift"]))
    }

    @Test func testsNeverBuildARealPoster() throws {
        let files = try SwiftSource.files(under: Self.tests)
        for token in [
            "Real" + "EventSink(", "Real" + "KeyLayoutSource(", "Real" + "AXEditBackend(",
            "Launch" + "Trust.open(",
            "Launch" + "Trust.trustedURL(", "Launch" + "Trust.isRunning(",
        ] {
            #expect(Self.hits(token, files).isEmpty, "\(token)")
        }
    }

    /// G3: effects (posts, AX writes, opens) are called only from the executor, which only runs a `Passed`.
    @Test func effectsHappenOnlyInTheExecutor() throws {
        let files = try SwiftSource.files(under: Self.sources).filter { $0.path.hasPrefix("HCClient/") }
        #expect(Self.hits("ledger.down(", files) == ["HCClient/ActExecutor.swift"])
        #expect(Self.hits("edit.setSelectedText(", files) == ["HCClient/ActExecutor.swift"])
        #expect(Self.hits("launcher.open(", files) == ["HCClient/ActExecutor.swift"])
        let checks = try #require(files.first { $0.path == "HCClient/ActChecks.swift" })
        #expect(SwiftSource.code(checks.text).contains("fileprivate init("))
    }

    /// Rev 3 W1 (c): the harness override is read only inside `#if HC_LIVE_HARNESS`, and only in LaunchTrust.
    @Test func theLaunchTestRootExistsOnlyUnderTheHarnessFlag() throws {
        let token = "HC_LAUNCH" + "_TEST_ROOT"
        let files = try SwiftSource.files(under: Self.sources)
        #expect(Self.hits(token, files, keepStrings: true) == ["HCClient/LaunchTrust.swift"])
        let text = try #require(files.first { $0.path == "HCClient/LaunchTrust.swift" }).text
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        var inside = false
        for line in lines {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed == "#if HC_LIVE_HARNESS" { inside = true }
            if trimmed == "#endif" { inside = false }
            if line.contains(token) { #expect(inside, "\(line)") }
        }
    }

    /// Rev 3 W1 (d): no build path passes the harness flag or the harness build folder.
    @Test func noShippedBuildPathUsesTheHarness() throws {
        let repo = ClientPaths.app.deletingLastPathComponent()
        let flag = "HC_LIVE" + "_HARNESS"
        let folder = ".build" + "-harness"
        let paths = ["Makefile", "init.sh", "app/Package.swift"]
        for path in paths {
            let url = repo.appendingPathComponent(path)
            guard let text = try? String(contentsOf: url, encoding: .utf8) else { continue }
            #expect(!text.contains(flag) && !text.contains(folder), "\(path)")
        }
        let cli = repo.appendingPathComponent("brain/hc/cli")
        let names = (try? FileManager.default.contentsOfDirectory(atPath: cli.path)) ?? []
        for name in names where name.hasSuffix(".py") {
            let text = (try? String(contentsOf: cli.appendingPathComponent(name), encoding: .utf8)) ?? ""
            #expect(!text.contains(flag) && !text.contains(folder), "\(name)")
        }
    }
}
