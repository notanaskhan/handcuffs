import Foundation
import Testing

/// F069 static guardrails (§ 5, R2.3, R2.9, R2.10, R2.15, R2.16, Rev 2.1 R2.1.3). Each message says how to fix.
/// Banned names are spelled in pieces so this file never matches its own scans.
@Suite struct OverlayGuardrailTests {
    static let fix = "Fix: keep the overlay as docs/sprints/F069.md § 5 and ADR 0049 say"
    static let overlayAndClient = OverlayPaths.tree(["HCOverlay", "HCClient", "hc-client"])

    static func squeezed(_ code: String) -> String { code.filter { !$0.isWhitespace } }

    /// G-O1: nothing in the overlay or the client's entry activates an app or makes a window key, main or first
    /// responder; never the `.regular` policy; only the renderer orders a window front. (The gated
    /// bring-forward's activation lives in HCReach behind the F053 ladder; DispatchSource `activate()` in
    /// HCClient starts a timer, not an app.)
    @Test func neverTakesFocus() {
        let banned = [
            "." + "activate(", "activateIgnoring" + "OtherApps", "NSRunningApplication" + ".current.activate",
            "makeKey" + "AndOrderFront", ".makeKey" + "(", ".makeMain" + "(", ".becomeKey" + "(",
            "becomeFirst" + "Responder", "makeFirst" + "Responder", ".orderFront" + "(",
        ]
        for file in OverlayPaths.tree(["HCOverlay"]) + Self.clientEntry {
            for token in banned where file.code.contains(token) {
                Issue.record("\(file.path) contains \(token). \(Self.fix)")
            }
            #expect(!Self.squeezed(file.code).contains("." + "regular"), "\(file.path). \(Self.fix)")
        }
        let fronts = Self.overlayAndClient.filter { $0.code.contains("orderFront" + "Regardless") }.map(
            \.path)
        #expect(fronts == ["HCOverlay/PanelRenderer.swift"], "\(fronts). \(Self.fix)")
    }

    /// ClientApp and ClientWiring: the client's entry (the act path elsewhere in HCClient may read policies).
    static var clientEntry: [(path: String, code: String)] {
        Self.overlayAndClient.filter {
            ["HCClient/ClientApp.swift", "HCClient/ClientWiring.swift"].contains($0.path)
                || $0.path.hasPrefix("hc-client/")
        }
    }

    /// G-O2: click-through set once, to true, in the panel; no mouse handling anywhere in the overlay; the
    /// panel and the view opt out of accessibility (M27).
    @Test func neverInterceptsClicks() {
        let overlay = OverlayPaths.tree(["HCOverlay"])
        let sets = overlay.flatMap { file in
            file.code.split(separator: "\n").filter { $0.contains("ignores" + "MouseEvents") }
                .map { "\(file.path): \(Self.squeezed(String($0)))" }
        }
        #expect(
            sets == ["HCOverlay/OverlayPanel.swift: ignores" + "MouseEvents=true"], "\(sets). \(Self.fix)")
        let banned = [
            "NSTracking" + "Area", "addGlobalMonitor" + "ForEvents", "addLocalMonitor" + "ForEvents",
            "acceptsFirst" + "Mouse", "func mouse" + "Down", "GestureRecognizer",
        ]
        for file in overlay {
            for token in banned where file.code.contains(token) {
                Issue.record("\(file.path) contains \(token). \(Self.fix)")
            }
        }
        for name in ["OverlayPanel.swift", "AgentCursorView.swift"] {
            let code = OverlayPaths.code(OverlayPaths.sources.appendingPathComponent(name))
            #expect(code.contains("setAccessibility" + "Element(false)"), "\(name). \(Self.fix)")
        }
    }

    /// G-O3: HCOverlay imports AppKit, Foundation, CoreGraphics, Synchronization and HCProtocol only; the
    /// package keeps it on HCProtocol.
    @Test func importsAndPackage() {
        let allowed: Set<String> = [
            "import AppKit", "import CoreGraphics", "import Foundation", "import HCProtocol",
            "import Synchronization",
        ]
        for file in OverlayPaths.tree(["HCOverlay"]) {
            let imports = file.code.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { $0.hasPrefix("import ") || $0.hasPrefix("@testable") }
            #expect(imports.allSatisfy(allowed.contains), "\(file.path): \(imports). \(Self.fix)")
        }
        let manifest = OverlayPaths.read(OverlayPaths.app.appendingPathComponent("Package.swift"))
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(lines.contains(".target(name: \"HCOverlay\", dependencies: [\"HCProtocol\"]),"))
    }

    /// G-O6: nothing terminates the app; a quit goes through the guard (R2.3).
    @Test func neverTerminates() {
        for file in Self.overlayAndClient {
            for token in [".terminate" + "(", "NSApp" + ".terminate"] {
                #expect(!file.code.contains(token), "\(file.path): \(token). \(Self.fix)")
            }
        }
    }

    /// G-O7 / G-O8 (R2.9): no NSWorkspace notifications and no main-queue work in the act path's targets.
    @Test func noRunLoopAssumptionsInTheActPath() {
        for file in OverlayPaths.tree(["HCClient", "HCReach", "HCAccess", "HCOverlay"]) {
            #expect(!file.code.contains("notification" + "Center"), "\(file.path). \(Self.fix)")
            #expect(!file.code.contains("didActivate" + "Application"), "\(file.path). \(Self.fix)")
        }
        for file in OverlayPaths.tree(["HCClient", "HCReach", "HCAccess"]) {
            #expect(!file.code.contains("DispatchQueue" + ".main"), "\(file.path). \(Self.fix)")
        }
    }

    /// G-O9 (R2.10): no resolver compares app names.
    @Test func noResolutionByName() {
        for file in OverlayPaths.tree(["HCReach", "HCClient"]) {
            let squeezed = Self.squeezed(file.code)
            for token in [
                "localized" + "Name==", "==localized" + "Name", ".localized" + "Name." + "contains",
            ] {
                #expect(!squeezed.contains(token), "\(file.path): \(token). \(Self.fix)")
            }
        }
    }

    /// G-O11 (R2.16): no overlay test orders a window front, makes it key, displays it or runs a loop.
    @Test func testsNeverShowAWindow() {
        let dirs = [OverlayPaths.tests]
        let clientOverlay = OverlayPaths.swiftFiles(
            in: OverlayPaths.allTests.appendingPathComponent("HCClientTests")
        )
        .filter {
            $0.lastPathComponent.hasPrefix("Overlay") || $0.lastPathComponent.hasPrefix("ClientWiring")
        }
        let files = dirs.flatMap { OverlayPaths.swiftFiles(in: $0) } + clientOverlay
        let banned = [
            ".orderFront", ".makeKey", ".display" + "()", ".run" + "()", "NSApplication" + ".shared",
        ]
        for file in files where file.lastPathComponent != "OverlayGuardrailTests.swift" {
            let code = OverlayPaths.code(file)
            for token in banned where code.contains(token) {
                Issue.record("\(file.lastPathComponent) contains \(token). \(Self.fix)")
            }
        }
    }

    /// G-O12 (Rev 2.1 R2.1.3): the latch observer runs inside the stop tap's callback: `hideAll()` only, and it
    /// is wired before the tap starts and before the signal handlers exist.
    @Test func latchObserverOnlyHidesAndComesFirst() throws {
        let wiring = OverlayPaths.code(
            OverlayPaths.allSources.appendingPathComponent("HCClient/ClientWiring.swift"))
        let body = try #require(wiring.components(separatedBy: "onTrigger").dropFirst().first)
        let closure = try #require(body.components(separatedBy: "}").first)
        #expect(Self.squeezed(closure) == "{_inoverlay.hideAll()", "\(closure). \(Self.fix)")
        let app = OverlayPaths.code(
            OverlayPaths.allSources.appendingPathComponent("HCClient/ClientApp.swift"))
        let wired = try #require(app.range(of: "ClientWiring.overlay("))
        let prepared = try #require(app.range(of: "overlay.prepare("))
        let signals = try #require(app.range(of: "ExitSignals.install"))
        let tap = try #require(app.range(of: "monitor.start()"))
        #expect(wired.lowerBound < signals.lowerBound && wired.lowerBound < tap.lowerBound, "\(Self.fix)")
        #expect(prepared.lowerBound < tap.lowerBound, "\(Self.fix)")
    }
}

/// Evaluator L-c (G-O4, Swift side): every Swift test that spawns the real hc-client turns its overlay off.
@Suite struct SwiftSpawnerGuardrailTests {
    static func spawnersWithoutTheSwitch(_ files: [(name: String, code: String)]) -> [String] {
        files.filter { $0.code.contains("clientBinary" + "()") && !$0.code.contains("HC_" + "OVERLAY") }.map(
            \.name)
    }

    @Test func everySwiftSpawnerTurnsTheOverlayOff() {
        let dirs = (try? FileManager.default.contentsOfDirectory(atPath: OverlayPaths.allTests.path)) ?? []
        let files = dirs.flatMap { dir in
            OverlayPaths.swiftFiles(in: OverlayPaths.allTests.appendingPathComponent(dir))
                .map { ("\(dir)/\($0.lastPathComponent)", OverlayPaths.read($0)) }
        }
        #expect(files.contains { $0.0.hasSuffix("ClientProcessTests.swift") })
        #expect(Self.spawnersWithoutTheSwitch(files.map { (name: $0.0, code: $0.1) }) == [])
    }

    @Test func aPlantedSpawnerIsCaught() {
        let planted = [(name: "X.swift", code: "process.executableURL = try clientBinary" + "()")]
        #expect(Self.spawnersWithoutTheSwitch(planted) == ["X.swift"])
    }
}
