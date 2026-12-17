import Foundation
import Testing

/// Static checks: packaging, imports, no posting, listen-only, reset scope (contract Rev 2 items 6, 7).
extension HCStopTests {
    /// Spelled in pieces so this file does not match its own scan.
    private static let realName = "Real" + "TapBackend"

    private static var realFile: URL { StopPaths.sources.appendingPathComponent("\(realName).swift") }

    @Test func noTestFileReferencesTheRealBackend() throws {
        let files =
            try StopPaths.swiftFiles(in: StopPaths.tests) + StopPaths.swiftFiles(in: StopPaths.support)
        #expect(files.count >= 6)
        for file in files {
            #expect(!(try StopPaths.read(file)).contains(Self.realName), "\(file.lastPathComponent)")
        }
    }

    @Test func stopImportsOnlyHCProtocolFoundationAndCoreGraphics() throws {
        let files = try StopPaths.swiftFiles(in: StopPaths.sources)
        #expect(files.map(\.lastPathComponent).contains("\(Self.realName).swift"))
        let allowed = ["import CoreGraphics", "import Foundation", "import HCProtocol"]
        for file in files {
            let imports = try StopPaths.read(file).split(separator: "\n")
                .filter { $0.hasPrefix("import ") || $0.contains("@_exported") || $0.contains("@testable") }
                .map(String.init)
            #expect(imports.allSatisfy(allowed.contains), "\(file.lastPathComponent): \(imports)")
            let code = try StopPaths.code(file)
            #expect(!code.contains("Fake"), "\(file.lastPathComponent)")
            #expect(!code.contains("HCStopTestSupport"), "\(file.lastPathComponent)")
        }
    }

    @Test func packageKeepsStopOnHCProtocolAndFakesOutOfProduction() throws {
        let manifest = try StopPaths.read(StopPaths.app.appendingPathComponent("Package.swift"))
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(
            lines.filter { $0.contains("name: \"HCStop\"") } == [
                ".target(name: \"HCStop\", dependencies: [\"HCProtocol\"]),"
            ])
        let support = lines.filter { $0.contains("HCStopTestSupport") }
        #expect(support.count >= 2)
        for line in support where !line.hasPrefix(".target(name: \"HCStopTestSupport\"") {
            #expect(line.hasPrefix(".testTarget("), "\(line)")
        }
        let others = try FileManager.default.contentsOfDirectory(atPath: StopPaths.allSources.path)
            .filter { $0 != "HCStopTestSupport" }
        for dir in others {
            let url = StopPaths.allSources.appendingPathComponent(dir)
            for file in (try? StopPaths.swiftFiles(in: url)) ?? [] {
                #expect(
                    !(try StopPaths.read(file)).contains("HCStopTestSupport"),
                    "\(dir)/\(file.lastPathComponent)")
            }
        }
    }

    @Test func stopNeverPostsInputOrFilters() throws {
        let forbidden = [
            "post(tap:", "postToPid", "postToPSN", "tapPostEvent", "CGEventPost", "CGEventTapPostEvent",
            ".post(",
            ".defaultTap", "kCGEventTapOptionDefault", "AXUIElementPostKeyboardEvent",
        ]
        for file in try StopPaths.swiftFiles(in: StopPaths.sources) {
            let text = try StopPaths.read(file)
            for token in forbidden {
                #expect(!text.contains(token), "\(file.lastPathComponent) contains \(token)")
            }
        }
    }

    @Test func realBackendIsAListenOnlySessionTapThatPassesEventsThrough() throws {
        let code = try StopPaths.code(Self.realFile)
        for token in [
            "CGEvent.tapCreate(", ".cgSessionEventTap", ".listenOnly", "CGPreflightListenEventAccess()",
            "CGEvent.tapEnable(", "CGEvent.tapIsEnabled(", "CFMachPortInvalidate(", "CFRunLoopStop(",
            "KeyEventDecoder.decode(", "return Unmanaged.passUnretained(event)",
        ] {
            #expect(code.contains(token), "missing \(token)")
        }
        #expect(!code.contains("return nil"))
        #expect(!code.contains("passRetained"))
        #expect(!code.contains("setIntegerValueField"))
        #expect(!code.contains("event.flags ="))
    }

    @Test func resetIsReferencedOnlyByItsDeclaration() throws {
        var hits: [String] = []
        let dirs = try FileManager.default.contentsOfDirectory(atPath: StopPaths.allSources.path)
        for dir in dirs {
            let url = StopPaths.allSources.appendingPathComponent(dir)
            for file in (try? StopPaths.swiftFiles(in: url)) ?? [] {
                let code = try StopPaths.code(file)
                guard dir == "HCStop" || dir == "HCStopTestSupport" || code.contains("import HCStop") else {
                    continue
                }
                for line in code.split(separator: "\n") where line.contains("reset") {
                    hits.append(
                        "\(dir)/\(file.lastPathComponent): \(line.trimmingCharacters(in: .whitespaces))")
                }
            }
        }
        #expect(hits == ["HCStop/StopLatch.swift: public func reset() {"], "\(hits)")
    }
}
