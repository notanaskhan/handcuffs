import Foundation
import Testing

/// F049 guardrails (contract § 6 G2-G4 and G8, Rev 3 W1 (d), security review MEDIUM): the real posting,
/// writing, layout and launch backends are built only by the client wiring, never in tests; effects happen
/// only in the executor; no launch override or harness flag exists in this slice; launch never activates;
/// the act path never touches the system-wide AX element. Each scan is a pure function with a planted test.
struct ActGuardrailTests {
    static var sources: URL { ClientPaths.app.appendingPathComponent("Sources") }
    static var tests: URL { ClientPaths.app.appendingPathComponent("Tests") }
    static var repo: URL { ClientPaths.app.deletingLastPathComponent() }
    /// vision-core (ADR 0075): the computer-use wiring builds its own read-only AX, pointer, layout and launch seams.
    static let wiring: Set<String> = [
        "HCClient/ClientApp.swift", "HCClient/ActWiring.swift", "HCClient/CuWiring.swift",
    ]
    static let realBuilders = [
        "Real" + "KeyLayoutSource(", "Real" + "AXEditBackend(", "Launch" + "Trust.open(",
        "Real" + "AXPressBackend(", "Real" + "Pointer(", "RealAX" + "HitTest(",
        "RealAX" + "SelectBackend(",
    ]

    static func hits(_ token: String, _ files: [SourceFile], keepStrings: Bool = false) -> Set<String> {
        Set(files.filter { SwiftSource.code($0.text, keepStrings: keepStrings).contains(token) }.map(\.path))
    }

    /// G2 over Sources: each real builder only in the wiring; the real sink only in ClientApp.
    static func g2Violations(_ files: [SourceFile]) -> [String] {
        var found: [String] = []
        for token in realBuilders where !hits(token, files).isSubset(of: wiring) {
            found.append("\(token) in \(hits(token, files).subtracting(wiring).sorted())")
        }
        let sink = hits("Real" + "EventSink(", files)
        // live map: the smoke probe (an executable, never bundled) posts on its own self-made target
        if !sink.isSubset(of: ["HCClient/ClientApp.swift", "hc-map-check/MapProbe.swift"]) {
            found.append("real sink in \(sink.sorted())")
        }
        return found
    }

    @Test func realBackendsAreBuiltOnlyInTheWiring() throws {
        #expect(Self.g2Violations(try SwiftSource.files(under: Self.sources)) == [])
    }

    @Test func plantedG2BuildersAreCaught() {
        let planted = [
            SourceFile(path: "HCClient/Sneaky.swift", text: "let s = Real" + "AXEditBackend()\n"),
            SourceFile(path: "HCClient/Other.swift", text: "let k = Real" + "EventSink()\n"),
        ]
        #expect(Self.g2Violations(planted).count == 2)
    }

    @Test func testsNeverBuildARealPoster() throws {
        let files = try SwiftSource.files(under: Self.tests)
        for token in Self.realBuilders + [
            "Real" + "EventSink(", "Launch" + "Trust.trustedURL(", "Launch" + "Trust.isRunning(",
        ] {
            #expect(Self.hits(token, files).isEmpty, "\(token)")
        }
    }

    /// G3: effects (posts, AX writes, opens) are called only from the executor, which only runs a `Passed`.
    @Test func effectsHappenOnlyInTheExecutor() throws {
        let files = try SwiftSource.files(under: Self.sources).filter { $0.path.hasPrefix("HCClient/") }
        // keystroke-typing (F184): the typing fallback is the one other key poster, run only by TextInsert/TextSet.
        // pointer-click (ADR 0071): the one button poster, run only by ActPress (`executor.ledger`).
        // vision-core (ADR 0075): CuInput posts a checked computer-use `input` (CuService runs it after CuChecks).
        let posters: Set = [
            "HCClient/ActExecutor.swift", "HCClient/TextType.swift", "HCClient/PointerClick.swift",
            "HCClient/CuInput.swift",
            // live map (v1.25): MapActor posts a checked `map_act` (MapService runs it after CuChecks)
            "HCClient/MapActor.swift",
        ]
        #expect(Self.hits("ledger.down(", files) == posters)
        #expect(Self.hits("ledger.up(", files) == posters)
        #expect(
            Self.hits(".button(", files) == [
                "HCClient/PointerClick.swift", "HCClient/HeldInputCodec.swift", "HCClient/CuInput.swift",
                "HCClient/MapActor.swift",
            ])
        // pointer-click ladder rung 3: the one selection write, only behind SelectRow's effect gate.
        #expect(Self.hits("io.select(", files) == ["HCClient/ClickLadder.swift"])
        // F060 focus-first: the one focus write, only behind FocusFirst's effect gate.
        #expect(Self.hits("edit.setFocused(", files) == ["HCClient/FocusFirst.swift"])
        // F058 TextInsert; F063 TextRestore (the undo's replace_range); chrome-typing TextSet (`set`); each
        // run only by ActExecutor.execute
        let writers: Set = [
            "HCClient/TextInsert.swift", "HCClient/TextRestore.swift", "HCClient/TextSet.swift",
        ]
        #expect(Self.hits("edit.setSelectedText(", files) == writers)
        #expect(Self.hits("edit.setSelectedRange(", files) == writers)
        // vision-p2 (ADR 0076): the computer-use launch moved with the other app-level routes to CuRoutes.
        #expect(
            Self.hits("launcher.open(", files) == ["HCClient/ActExecutor.swift", "HCClient/CuRoutes.swift"])
        let checks = try #require(files.first { $0.path == "HCClient/ActChecks.swift" })
        #expect(SwiftSource.code(checks.text).contains("fileprivate init("))
    }

    /// Security review MEDIUM: neither the launch override nor the harness flag exists in app/Sources.
    @Test func noLaunchOverrideOrHarnessFlagInTheSources() throws {
        let files = try SwiftSource.files(under: Self.sources)
        #expect(Self.hits("HC_LAUNCH" + "_TEST_ROOT", files, keepStrings: true).isEmpty)
        #expect(Self.hits("HC_LIVE" + "_HARNESS", files, keepStrings: true).isEmpty)
    }

    /// M24, changed by music-fixes (human 2026-12-22): a launch shows the app it opens ("open Music" must bring
    /// Music to the front). Only `LaunchTrust.open` (the gated launch act) and the manual tool's probe-only rung
    /// ask LaunchServices to activate; nothing else sets `activates`. reach-any (ADR 0070): the bring-forward's
    /// reopen of the ticketed running app (its trusted copy only) activates too. vision-p2 (ADR 0076): the
    /// computer-use `open_url` opens the gated URL with exactly the browser the gate resolved, activating it.
    @Test func onlyTheLaunchActActivates() throws {
        let files = try SwiftSource.files(under: Self.sources)
        let squeezed = files.map { ($0.path, SwiftSource.squeezed($0.text, keepStrings: true)) }
        let activating = squeezed.filter { $0.1.contains(".activates=true") }.map(\.0).sorted()
        #expect(
            activating == [
                "HCClient/CuSystem.swift", "HCClient/LaunchTrust.swift", "HCReach/Real" + "Reopen.swift",
                "hc-bring-check/ProbeOnly" + "Rungs.swift",
            ])
        #expect(squeezed.filter { $0.1.contains(".activates=false") }.isEmpty)
        let trust = try #require(squeezed.first { $0.0 == "HCClient/LaunchTrust.swift" })
        #expect(trust.1.contains("configuration.activates=true"))
    }

    /// G8: the act path's AX calls never touch the system-wide element (ADR 0024).
    @Test func theActPathNeverUsesTheSystemWideElement() throws {
        let token = "AXUIElement" + "CreateSystemWide"
        let files = try SwiftSource.files(under: Self.sources).filter {
            $0.path.hasPrefix("HCClient/Act") || $0.path == "HCAccess/RealAXEditBackend.swift"
                || $0.path == "HCClient/TextInsert.swift"
                || $0.path == "HCClient/TextType.swift" || $0.path == "HCClient/FocusFirst.swift"
                || $0.path == "HCAccess/RealAXPressBackend.swift"
        }
        #expect(files.count >= 5)
        #expect(Self.hits(token, files, keepStrings: true).isEmpty)
    }

    /// V4: ClientApp reads the sleep gap at every heartbeat (the `tap` closure).
    @Test func theHeartbeatReadsTheSleepGap() throws {
        let app = try #require(
            try SwiftSource.files(under: Self.sources).first {
                $0.path == "HCClient/ClientApp.swift"
            })
        #expect(SwiftSource.squeezed(app.text).contains("acts.heartbeat()"))
    }

    // MARK: W1 (d): no shipped build path uses the harness

    static let harnessTokens = ["HC_LIVE" + "_HARNESS", ".build" + "-harness"]

    /// Every build-path file under the repo: fixed files plus every file under the build-script folders.
    /// An unreadable file is a violation (never skipped).
    static func w1Violations(root: URL) -> [String] {
        let fm = FileManager.default
        var paths = ["Makefile", "init.sh", "app/Package.swift"]
        for folder in ["scripts/release", ".github/workflows", "brain/hc/cli"] {
            let dir = root.appendingPathComponent(folder)
            guard let walker = fm.enumerator(atPath: dir.path) else { continue }
            for case let name as String in walker {
                var isDir: ObjCBool = false
                fm.fileExists(atPath: dir.appendingPathComponent(name).path, isDirectory: &isDir)
                // Build output (bytecode caches) isn't a build path; brain/hc/cli is scanned as Python source.
                if isDir.boolValue || name.contains("__pycache__") { continue }
                if folder == "brain/hc/cli", !name.hasSuffix(".py") { continue }
                paths.append("\(folder)/\(name)")
            }
        }
        var found: [String] = []
        for path in paths {
            let url = root.appendingPathComponent(path)
            guard fm.fileExists(atPath: url.path) else { continue }
            guard let text = try? String(contentsOf: url, encoding: .utf8) else {
                found.append("\(path): unreadable")
                continue
            }
            for token in harnessTokens where text.contains(token) { found.append("\(path): \(token)") }
        }
        return found
    }

    @Test func noShippedBuildPathUsesTheHarness() {
        #expect(Self.w1Violations(root: Self.repo) == [])
    }

    @Test func plantedHarnessUsesAndUnreadableFilesAreCaught() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("w1-\(UUID().uuidString)")
        let fm = FileManager.default
        try fm.createDirectory(
            at: root.appendingPathComponent("scripts/release"), withIntermediateDirectories: true)
        try fm.createDirectory(
            at: root.appendingPathComponent(".github/workflows"), withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: root) }
        try ("swift build -Xswiftc -D" + "HC_LIVE" + "_HARNESS\n").write(
            to: root.appendingPathComponent("scripts/release/build.sh"), atomically: true, encoding: .utf8)
        try ("run: swift build --scratch-path .build" + "-harness\n").write(
            to: root.appendingPathComponent(".github/workflows/ci.yml"), atomically: true, encoding: .utf8)
        try Data([0xFF, 0xFE, 0xFD]).write(to: root.appendingPathComponent("Makefile"))
        let found = Self.w1Violations(root: root)
        #expect(found.contains { $0.hasPrefix("scripts/release/build.sh") })
        #expect(found.contains { $0.hasPrefix(".github/workflows/ci.yml") })
        #expect(found.contains("Makefile: unreadable"))
    }
}
