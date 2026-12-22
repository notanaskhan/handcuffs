import Foundation
import HCReach
import Testing

/// Static checks: packaging, imports, and a read-only scan of the real backends (Rev 2 items 4, 10).
extension HCReachTests {
    /// Spelled in pieces so this file does not match its own scan.
    private static let realNames = ["Real" + "Workspace", "Real" + "AXCounter"]
    /// F052: the activation backends. Not read-only by design (ADR 0024), so they are pinned by
    /// `BringForwardScan` instead of `realBackendsAreReadOnly`.
    private static let activationNames = [
        "Real" + "Activator", "Real" + "Frontmost", "Real" + "AppFront", "Real" + "AXRaise",
        // reach-any (ADR 0069): the window steps, pinned by BringForwardScan.
        "Real" + "Unhide", "RealAX" + "Unminimize", "Real" + "Reopen", "Real" + "WindowRepair",
    ]

    /// Source with `//` comments removed, so docstrings may describe what the code never does.
    private static func code(_ file: URL) throws -> String {
        try ReachPaths.read(file).split(separator: "\n", omittingEmptySubsequences: false)
            .map { line in line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line) }
            .joined(separator: "\n")
    }

    private static func realFile(_ name: String) -> URL {
        ReachPaths.sources.appendingPathComponent("\(name).swift")
    }

    @Test func noTestFileReferencesTheRealBackends() throws {
        let files =
            try ReachPaths.swiftFiles(in: ReachPaths.tests) + ReachPaths.swiftFiles(in: ReachPaths.support)
        #expect(files.count >= 5)
        for file in files {
            let text = try ReachPaths.read(file)
            for name in Self.realNames + Self.activationNames {
                #expect(!text.contains(name), "\(file.lastPathComponent) mentions \(name)")
            }
        }
    }

    @Test func reachImportsHCProtocolAndOSFrameworksOnly() throws {
        let files = try ReachPaths.swiftFiles(in: ReachPaths.sources)
        #expect(Set(Self.realNames.map { "\($0).swift" }).isSubset(of: files.map(\.lastPathComponent)))
        for file in files {
            let imports = try ReachPaths.read(file).split(separator: "\n")
                .filter { $0.hasPrefix("import ") || $0.contains("@_exported") || $0.contains("@testable") }
                .map(String.init)
            let isReal = (Self.realNames + Self.activationNames).contains {
                file.lastPathComponent == "\($0).swift"
            }
            let allowed =
                isReal
                ? [
                    "import AppKit", "import ApplicationServices", "import CoreGraphics", "import Foundation",
                    "import HCProtocol",
                ]
                : ["import Foundation", "import HCProtocol"]
            #expect(imports.allSatisfy(allowed.contains), "\(file.lastPathComponent): \(imports)")
            #expect(!(try Self.code(file)).contains("HCAccess"), "\(file.lastPathComponent)")
            #expect(!(try Self.code(file)).contains("Fake"), "\(file.lastPathComponent)")
        }
    }

    @Test func packageKeepsReachOnHCProtocolAndFakesOutOfProduction() throws {
        let manifest = try ReachPaths.read(ReachPaths.app.appendingPathComponent("Package.swift"))
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(
            lines.filter { $0.contains("name: \"HCReach\"") } == [
                ".target(name: \"HCReach\", dependencies: [\"HCProtocol\"]),"
            ])
        let support = lines.filter { $0.contains("HCReachTestSupport") }
        #expect(support.count >= 2)
        for line in support where !line.hasPrefix(".target(name: \"HCReachTestSupport\"") {
            #expect(line.hasPrefix(".testTarget("), "\(line)")
        }
        for file in try ReachPaths.swiftFiles(in: ReachPaths.sources) {
            #expect(!(try ReachPaths.read(file)).contains("HCReachTestSupport"), "\(file.lastPathComponent)")
        }
    }

    @Test func realBackendsAreReadOnly() throws {
        let forbidden = [
            "AXUIElementSetAttributeValue", "AXUIElementPerformAction", "kAXRaiseAction", "kAXPressAction",
            ".activate(", "activate(options", "NSWorkspace", ".open(", "openApplication", "CGEvent",
            "kCGWindowName", "CGWindowListCreateImage", "SCScreenshot", "setFrame", "hide()", "terminate(",
        ]
        for name in Self.realNames {
            let text = try Self.code(Self.realFile(name))
            for token in forbidden {
                #expect(!text.contains(token), "\(name) contains \(token)")
            }
        }
    }

    @Test func realBackendsSetTheMessagingTimeoutBeforeReadingWindows() throws {
        for name in Self.realNames {
            let text = try Self.code(Self.realFile(name))
            let timeout = try #require(text.range(of: "AXUIElementSetMessagingTimeout("), "\(name)")
            let windows = try #require(text.range(of: "kAXWindowsAttribute"), "\(name)")
            #expect(timeout.lowerBound < windows.lowerBound, "\(name)")
        }
    }

    @Test func realWorkspaceFiltersWindowsByOwnerPID() throws {
        let text = try Self.code(Self.realFile(Self.realNames[0]))
        #expect(text.contains("kCGWindowOwnerPID"))
        #expect(text.contains("== pid"))
        #expect(text.contains("GloballyEnabled"))
        #expect(text.contains("com.apple.WindowManager"))
    }
}
