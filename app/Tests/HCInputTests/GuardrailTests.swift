import Foundation
import Testing

/// Static checks: posting lives in one file, the ledger is the only poster, packaging, imports,
/// no unseal (contract "Static checks", Rev 2, security review). Every scan is recursive and strips
/// comments and string literals with a string-aware scanner (`SwiftSource`).
extension HCInputTests {
    private static var sourceFiles: [SourceFile] {
        get throws { try SwiftSource.files(under: InputPaths.allSources) }
    }

    private static var testFiles: [SourceFile] {
        get throws { try SwiftSource.files(under: InputPaths.allTests) }
    }

    private static func file(_ path: String) throws -> SourceFile {
        try #require(try sourceFiles.first { $0.path == path }, "\(path)")
    }

    @Test func postingAPIsTheRealSinkAndPostLiveOnlyWhereAllowed() throws {
        let sourceHits = ScanRules.sourceHits(try Self.sourceFiles)
        let testHits = ScanRules.testHits(try Self.testFiles)
        #expect(sourceHits.isEmpty, "\(sourceHits)")
        #expect(testHits.isEmpty, "\(testHits)")
    }

    // MARK: - Planted bypasses (each must be caught)

    @Test func plantedNestedPostToPidIsCaught() {
        let planted = SourceFile(
            path: "HCClient/Nested/Deep.swift", text: "func f(e: CGEvent) { e.postToPid(1) }")
        #expect(ScanRules.sourceHits([planted]) == ["HCClient/Nested/Deep.swift: postToPid"])
        #expect(
            !ScanRules.testHits([SourceFile(path: "HCClientTests/Sub/X.swift", text: planted.text)]).isEmpty)
    }

    @Test func plantedNestedRealSinkPostIsCaught() {
        let planted = SourceFile(
            path: "HCClient/Nested/Wire.swift", text: "\(ScanRules.realName)().post(event)")
        // The call form is also a `post(` hit (evaluator note on b513f00).
        #expect(
            ScanRules.sourceHits([planted]) == [
                "HCClient/Nested/Wire.swift: post(", "HCClient/Nested/Wire.swift: \(ScanRules.realName)",
                "HCClient/Nested/Wire.swift: .post",
            ])
        let wiring = SourceFile(path: ScanRules.wiringPath, text: "let sink = \(ScanRules.realName)()")
        #expect(ScanRules.sourceHits([wiring]).isEmpty)
    }

    @Test func plantedPostAsAFunctionValueIsCaught() {
        for text in ["let p = s.post", "let p = s.post\n", "call(s .post )", "s.post(e)"] {
            let isCall = text.hasSuffix("(e)")
            #expect(
                ScanRules.sourceHits([SourceFile(path: "HCClient/A.swift", text: text)])
                    == (isCall ? ["HCClient/A.swift: post("] : []) + ["HCClient/A.swift: .post"])
            #expect(
                ScanRules.testHits([SourceFile(path: "HCClientTests/A.swift", text: text)])
                    == (isCall ? ["HCClientTests/A.swift: post("] : []) + ["HCClientTests/A.swift: .post"])
        }
        let ledger = SourceFile(path: ScanRules.ledgerPath, text: "try sink.post(event)")
        #expect(ScanRules.sourceHits([ledger]).isEmpty)
        let fine = SourceFile(path: "HCClient/A.swift", text: "let poster = s.postal; x.posted()")
        #expect(ScanRules.sourceHits([fine]).isEmpty)
    }

    @Test func plantedCallAfterAURLStringIsCaught() {
        let text = "let u = \"http://x\"; CGEventPost(.cghidEventTap, e)"
        #expect(
            ScanRules.sourceHits([SourceFile(path: "HCClient/A.swift", text: text)]) == [
                "HCClient/A.swift: CGEventPost", "HCClient/A.swift: .cghidEventTap",
            ])
        // pointer-click: a pointer warp or HID-tap post outside the real sink's file is a hit too.
        for token in ["CGWarpMouseCursorPosition(p)", "e.post(tap: .cghidEventTap)"] {
            #expect(!ScanRules.sourceHits([SourceFile(path: "HCClient/B.swift", text: token)]).isEmpty)
        }
    }

    @Test func plantedCallInsideAnInterpolationIsCaught() {
        let text = "log(\"sent \\(e.postToPid(1))\")"
        #expect(
            ScanRules.sourceHits([SourceFile(path: "HCClient/A.swift", text: text)]) == [
                "HCClient/A.swift: postToPid"
            ])
    }

    /// Comments are never hits. String text is not a hit in tests, but is in Sources (re-check item 1).
    @Test func tokensOnlyInCommentsOrStringsAreNotHitsInTests() {
        let comments = """
            // e.postToPid(1)
            /* CGEventPost( /* nested */ ) */
            """
        let strings = """
            let a = "postToPid"
            let b = #"s.post("x")"#
            let c = \"\"\"
                CGEvent(keyboardEventSource: nil)
                \"\"\"
            """
        #expect(ScanRules.sourceHits([SourceFile(path: "HCClient/A.swift", text: comments)]).isEmpty)
        #expect(
            ScanRules.testHits([SourceFile(path: "HCClientTests/A.swift", text: comments + strings)]).isEmpty)
        #expect(
            ScanRules.sourceHits([SourceFile(path: "HCClient/A.swift", text: strings)]) == [
                "HCClient/A.swift: postToPid", "HCClient/A.swift: CGEvent(keyboardEventSource",
                "HCClient/A.swift: .post",
            ])
    }

    @Test func theLoaderFindsNestedFolders() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("hc-f032-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: root) }
        let deep = root.appendingPathComponent("HCClient/Nested/Deeper")
        try FileManager.default.createDirectory(at: deep, withIntermediateDirectories: true)
        try "e.postToPid(1)".write(
            to: deep.appendingPathComponent("X.swift"), atomically: true, encoding: .utf8)
        let files = try SwiftSource.files(under: root)
        #expect(files.map(\.path) == ["HCClient/Nested/Deeper/X.swift"])
        #expect(ScanRules.sourceHits(files) == ["HCClient/Nested/Deeper/X.swift: postToPid"])
    }

    @Test func theRealTreeIsScannedRecursively() throws {
        let paths = try Self.sourceFiles.map(\.path)
        #expect(paths.contains(ScanRules.realPath))
        #expect(paths.contains(ScanRules.ledgerPath))
        #expect(try Self.testFiles.map(\.path).contains("HCInputTests/GuardrailTests.swift"))
    }

    // MARK: - The real sink, imports, packaging, seal

    @Test func realSinkPostsKeysToAPidAndClicksAtTheHIDTap() throws {
        let code = SwiftSource.squeezed(try Self.file(ScanRules.realPath).text)
        for token in [
            "postToPid(", "CGEvent(keyboardEventSource:", "CGEvent(mouseEventSource:", ".leftMouseDown",
            ".leftMouseUp", ".rightMouseDown", ".rightMouseUp", ".otherMouseDown", ".otherMouseUp", ".flags=",
            "EventSinkError.couldNotCreate",
            // keystroke-typing (F184): a key's Unicode string, capped at the ledger's limit, keys only.
            "keyboardSetUnicodeString(stringLength:units.count,unicodeString:units.baseAddress)",
            "event.text.count<=HeldLedger.maxUnicodeUnits", "ifcase.key=event.input,!event.text.isEmpty",
        ] {
            #expect(code.contains(token), "missing \(token)")
        }
        for token in [".cgSessionEventTap", ".cgAnnotatedSessionEventTap", "stateID", ".zero", "postToPSN"] {
            #expect(!code.contains(token), "contains \(token)")
        }
        // pointer-click (ADR 0071): exactly one HID-tap post, only for a button, and keys still go to a pid;
        // one pointer read, one warp, no other source or tap.
        let once = [
            "ifcase.button=event.input{ifevent.clickState>0{"
                + "cgEvent.setIntegerValueField(.mouseEventClickState,value:Int64(event.clickState))}"
                + "cgEvent.post(tap:.cghidEventTap)return}cgEvent.postToPid(pid_t(event.pid))",
            "CGEvent(source:nil)?.location", "CGWarpMouseCursorPosition(CGPoint(x:point.x,y:point.y))",
        ]
        for token in once { #expect(code.components(separatedBy: token).count == 2, "once: \(token)") }
        for token in ["CGEvent(source:", "CGWarpMouseCursorPosition("] {
            #expect(code.components(separatedBy: token).count == 2, "exactly one \(token)")
        }
        // vision-core (ADR 0073): a second HID-tap post, for pointer motion only (`postMotion`).
        // vision-p2 (ADR 0076): a third, for the three system chords only (`postChord`: ⌘Space for Spotlight,
        // ⌃←/⌃→ for Spaces). A pid-addressed key never reaches the system's hotkeys; the chord type is a closed
        // allowlist (`SystemChord`), and every chord is posted whole (down and up in one call).
        // sys-controls (ADR 0078): a fourth, for the system media and volume keys only (`postMedia`: one
        // NX_SUBTYPE_AUX_CONTROL_BUTTONS system-defined event pair from the closed `MediaKey` set, posted whole).
        // fix-actions: a fifth, one marked key-up for a chord modifier whose up was lost (`postModifierUp`, only
        // from HeldLedger.releaseChordModifier, only for a modifier the ledger chorded).
        for token in ["post(tap:", ".cghidEventTap"] {
            #expect(code.components(separatedBy: token).count == 6, "exactly five \(token)")
        }
        #expect(code.contains("publicfuncpostModifierUp(_modifier:Modifier)throws"))
        #expect(code.contains("publicfuncpostMedia(_key:MediaKey)throws"))
        #expect(code.contains("foreventinmedia{Self.mark(event)event.post(tap:.cghidEventTap)}"))
        #expect(code.components(separatedBy: "NSEvent.otherEvent(").count == 2)
        #expect(code.contains("cgEvent.flags=Self.flags(motion.flags)cgEvent.post(tap:.cghidEventTap)"))
        #expect(code.contains("foreventinevents{Self.mark(event)event.post(tap:.cghidEventTap)}"))
        #expect(code.contains("publicfuncpostChord(_chord:SystemChord)throws"))
        // vision-p2: the event-source marker, set in exactly one place, on every posted event.
        #expect(code.components(separatedBy: "setIntegerValueField(.eventSourceUserData").count == 2)
        #expect(code.components(separatedBy: "Self.mark(").count == 6)
    }

    @Test func inputImportsFoundationAndOnlyTheRealSinkImportsCoreGraphics() throws {
        let files = try Self.sourceFiles.filter { $0.target == "HCInput" }
        #expect(files.map(\.path).contains(ScanRules.realPath))
        for file in files {
            let imports = file.text.split(separator: "\n")
                .filter { $0.hasPrefix("import ") || $0.contains("@_exported") || $0.contains("@testable") }
                .map(String.init)
            // F049: the real keyboard-layout source reads Text Input Sources (Carbon HIToolbox).
            let allowed =
                file.path == ScanRules.realPath
                ? ["import AppKit", "import CoreGraphics", "import Foundation"]  // AppKit: NSEvent (ADR 0078)
                : file.path == "HCInput/RealKeyLayoutSource.swift"
                    ? ["import Carbon.HIToolbox", "import Dispatch", "import Foundation"]
                    : ["import Foundation"]
            #expect(imports.allSatisfy(allowed.contains), "\(file.path): \(imports)")
            let code = SwiftSource.code(file.text)
            #expect(!code.contains("Fake"), "\(file.path)")
            #expect(!code.contains("HCInputTestSupport"), "\(file.path)")
        }
    }

    @Test func eventSinkDeclaresTheOnlyPostEntry() throws {
        let code = SwiftSource.squeezed(try Self.file("HCInput/EventSink.swift").text)
        #expect(code.contains("funcpost(_event:InputEvent)throws"))
    }

    @Test func noTestFileNamesTheRealSink() throws {
        let files = try Self.testFiles + SwiftSource.files(under: InputPaths.support)
        #expect(files.count >= 10)
        for file in files {
            #expect(!file.text.contains(ScanRules.realName), "\(file.path)")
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
        for file in try Self.sourceFiles where file.target != "HCInputTestSupport" {
            #expect(!file.text.contains("HCInputTestSupport"), "\(file.path)")
        }
    }

    @Test func inputAndStopNeverImportEachOther() throws {
        for file in try Self.sourceFiles {
            if file.target.hasPrefix("HCInput") {
                #expect(!file.text.contains("import HCStop"), "\(file.path)")
            }
            if file.target.hasPrefix("HCStop") {
                #expect(!file.text.contains("import HCInput"), "\(file.path)")
            }
        }
    }

    @Test func theSealIsOnlyEverSetTrue() throws {
        let code = SwiftSource.code(try Self.file(ScanRules.ledgerPath).text)
        let assignments = code.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { $0.contains("sealed =") && !$0.hasPrefix("private var sealed") }
        // F033: `restoring` builds an already-sealed ledger (its one other assignment, also `true`).
        #expect(assignments == ["ledger.sealed = true", "sealed = true"], "\(assignments)")
        #expect(code.contains("private var sealed = false"))
    }
}
