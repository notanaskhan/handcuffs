import Foundation
import Testing

/// Static checks: posting lives in one file, the ledger is the only poster, packaging, imports,
/// no unseal (contract "Static checks", Rev 2 optional items).
extension HCInputTests {
    /// Spelled in pieces so this file does not match its own scans.
    private static let realName = "Real" + "EventSink"
    private static let realPath = "HCInput/\(realName).swift"

    /// APIs that post input. Only the real sink may name them, anywhere in app/Sources or app/Tests.
    private static let posting = [
        "post" + "ToPid", "post" + "ToPSN", "post" + "(tap:", "CGEvent" + "Post", "tap" + "PostEvent",
        "CGEventTap" + "PostEvent", "AXUIElement" + "PostKeyboardEvent", "keyboard" + "SetUnicodeString",
    ]

    /// APIs that build input events. Only the real sink may name them in app/Sources; in app/Tests only
    /// the F031 decoder test builds (never posts) a keyboard event.
    private static let building = [
        "CGEvent" + "(keyboardEventSource", "CGEvent" + "(mouseEventSource",
        "CGEvent" + "CreateKeyboardEvent",
        "CGEvent" + "CreateMouseEvent", "CGEvent" + "(scrollWheelEvent",
    ]

    /// Guardrail files that list the tokens as strings.
    private static let tokenLists = ["HCStopTests/GuardrailTests.swift", "HCInputTests/GuardrailTests.swift"]

    /// Token scans compare with all whitespace removed, so a line break inside a call can't hide it.
    private static func squeeze(_ text: String) -> String {
        text.filter { !$0.isWhitespace }
    }

    private static func compact(_ file: URL) throws -> String {
        squeeze(try InputPaths.code(file))
    }

    @Test func postingAndBuildingAPIsLiveOnlyInTheRealSink() throws {
        var hits: [String] = []
        for (dir, file) in try InputPaths.tree(InputPaths.allSources) {
            let code = try Self.compact(file)
            let path = "\(dir)/\(file.lastPathComponent)"
            for token in Self.posting + Self.building where code.contains(token) && path != Self.realPath {
                hits.append("\(path): \(token)")
            }
        }
        for (dir, file) in try InputPaths.tree(InputPaths.allTests) {
            let path = "\(dir)/\(file.lastPathComponent)"
            guard !Self.tokenLists.contains(path) else { continue }
            let code = try Self.compact(file)
            for token in Self.posting where code.contains(token) { hits.append("\(path): \(token)") }
            for token in Self.building where code.contains(token) {
                let allowed = path == "HCStopTests/DecoderTests.swift" && token == Self.building[0]
                if !allowed { hits.append("\(path): \(token)") }
            }
        }
        #expect(hits.isEmpty, "\(hits)")
    }

    @Test func realSinkPostsOnlyToAPid() throws {
        let code = try Self.compact(InputPaths.sources.appendingPathComponent("\(Self.realName).swift"))
        for token in [
            "postToPid(", "CGEvent(keyboardEventSource:", "CGEvent(mouseEventSource:", ".leftMouseDown",
            ".leftMouseUp", ".rightMouseDown", ".rightMouseUp", ".otherMouseDown", ".otherMouseUp",
            ".flags =",
        ] {
            #expect(code.contains(Self.squeeze(token)), "missing \(token)")
        }
        for token in [
            "post(tap:", ".cghidEventTap", ".cgSessionEventTap", ".cgAnnotatedSessionEventTap", "stateID",
        ] {
            #expect(!code.contains(Self.squeeze(token)), "contains \(token)")
        }
    }

    @Test func inputImportsFoundationAndOnlyTheRealSinkImportsCoreGraphics() throws {
        let files = try InputPaths.swiftFiles(in: InputPaths.sources)
        #expect(files.map(\.lastPathComponent).contains("\(Self.realName).swift"))
        for file in files {
            let imports = try InputPaths.read(file).split(separator: "\n")
                .filter { $0.hasPrefix("import ") || $0.contains("@_exported") || $0.contains("@testable") }
                .map(String.init)
            let isReal = file.lastPathComponent == "\(Self.realName).swift"
            let allowed = isReal ? ["import CoreGraphics", "import Foundation"] : ["import Foundation"]
            #expect(imports.allSatisfy(allowed.contains), "\(file.lastPathComponent): \(imports)")
            let code = try InputPaths.code(file)
            #expect(!code.contains("Fake"), "\(file.lastPathComponent)")
            #expect(!code.contains("HCInputTestSupport"), "\(file.lastPathComponent)")
        }
    }

    @Test func onlyTheLedgerCallsPost() throws {
        var callers: [String] = []
        for (dir, file) in try InputPaths.tree(InputPaths.allSources)
        where dir == "HCInput" || dir == "HCClient" {
            let path = "\(dir)/\(file.lastPathComponent)"
            if try Self.compact(file).contains(".post(") { callers.append(path) }
        }
        #expect(callers == ["HCInput/HeldLedger.swift"], "\(callers)")
        let sink = try Self.compact(InputPaths.sources.appendingPathComponent("EventSink.swift"))
        #expect(sink.contains(Self.squeeze("func post(_ event: InputEvent) throws")))
    }

    @Test func noTestFileNamesTheRealSink() throws {
        let files =
            try InputPaths.tree(InputPaths.allTests).map(\.file)
            + InputPaths.swiftFiles(in: InputPaths.support)
        #expect(files.count >= 10)
        for file in files {
            #expect(!(try InputPaths.read(file)).contains(Self.realName), "\(file.lastPathComponent)")
        }
    }

    @Test func packageKeepsInputDependencyFreeAndFakesOutOfProduction() throws {
        let manifest = try InputPaths.read(InputPaths.app.appendingPathComponent("Package.swift"))
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(lines.filter { $0.contains("name: \"HCInput\"") } == [".target(name: \"HCInput\"),"])
        let support = lines.filter { $0.contains("HCInputTestSupport") }
        #expect(support.count >= 2)
        for line in support where !line.hasPrefix(".target(name: \"HCInputTestSupport\"") {
            #expect(line.hasPrefix(".testTarget("), "\(line)")
        }
        for (dir, file) in try InputPaths.tree(InputPaths.allSources) where dir != "HCInputTestSupport" {
            #expect(
                !(try InputPaths.read(file)).contains("HCInputTestSupport"),
                "\(dir)/\(file.lastPathComponent)")
        }
    }

    @Test func inputAndStopNeverImportEachOther() throws {
        for (dir, file) in try InputPaths.tree(InputPaths.allSources) {
            let text = try InputPaths.read(file)
            if dir.hasPrefix("HCInput") {
                #expect(!text.contains("import HCStop"), "\(dir)/\(file.lastPathComponent)")
            }
            if dir.hasPrefix("HCStop") {
                #expect(!text.contains("import HCInput"), "\(dir)/\(file.lastPathComponent)")
            }
        }
    }

    @Test func theSealIsOnlyEverSetTrue() throws {
        let code = try InputPaths.code(InputPaths.sources.appendingPathComponent("HeldLedger.swift"))
        let assignments = code.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { $0.contains("sealed =") && !$0.hasPrefix("private var sealed") }
        #expect(assignments == ["sealed = true"], "\(assignments)")
        #expect(code.contains("private var sealed = false"))
    }
}
