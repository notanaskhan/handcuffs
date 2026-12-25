import Foundation
import Testing

/// F024 static checks: the single value-read call site, and the fakes kept out of production.
extension HCAccessSecureTests {
    /// Spelled in pieces so this file does not match its own scans.
    private static let axValueName = "kAX" + "ValueAttribute"
    private static let realBackend = "Real" + "AXBackend.swift"
    private static let guardCall = "SecureGuard." + "mayRequestValue("
    private static let testSupport = "HCAccess" + "TestSupport"

    /// (file, zero-based line, text) for every source line of the production HCAccess target.
    private func sourceLines() throws -> [(String, Int, String)] {
        let files = try AccessPaths.swiftFiles(in: AccessPaths.sources)
        #expect(files.count >= 6)
        return try files.flatMap { file in
            try AccessPaths.read(file).components(separatedBy: "\n").enumerated().map {
                (file.lastPathComponent, $0.offset, $0.element)
            }
        }
    }

    /// Any call whose last argument is `.value`: `read(node, .value)`, `attribute(x, .value)`, `isSettable(…)`.
    private static var valueCall: Regex<Substring> { #/\w+\(\s*[\w.]+\s*,\s*\.value\s*\)/# }

    @Test func valueIsReadAtExactlyOneSiteGatedByTheGuard() throws {
        let lines = try sourceLines()
        let calls = lines.filter { $0.2.contains(Self.valueCall) }
        let all = calls.filter { !$0.2.contains("settable(") && !$0.2.contains("isSettable(") }
        // F057 (ADR 0040): the press read-back's own value reads are checked in `readBackValueReads...`.
        let reads = all.filter { $0.0 != Self.readBackReader }
        #expect(reads.count == 1, "\(reads.map { "\($0.0):\($0.1 + 1)" })")
        let read = try #require(reads.first)
        // The read sits in the condition list of an `if`/`guard` that calls the guard first.
        let fileLines = lines.filter { $0.0 == read.0 }.map(\.2)
        let start = try #require(
            (0...read.1).last { index in
                let text = fileLines[index].trimmingCharacters(in: .whitespaces)
                return text.hasPrefix("if ") || text.hasPrefix("guard ")
            })
        let statement = fileLines[start...read.1].joined(separator: "\n")
        #expect(statement.contains(Self.guardCall), "\(statement)")
        let beforeRead = statement.components(separatedBy: Self.guardCall).dropFirst().joined()
        #expect(!beforeRead.contains("{"), "the read must be in the guarded condition list:\n\(statement)")
        // And the guard decides nothing anywhere else.
        let guardUses = lines.filter { $0.0 != "SecureGuard.swift" && $0.2.contains(Self.guardCall) }
        #expect(guardUses.count == 1)
    }

    @Test func settableValueIsCheckedOnlyForNonSecureRows() throws {
        let settable = try sourceLines().filter {
            $0.2.contains(Self.valueCall) && ($0.2.contains("settable(") || $0.2.contains("isSettable("))
        }
        #expect(settable.count == 1)
        for line in settable {
            #expect(line.2.contains("!secure"), "\(line.0):\(line.1 + 1)")
        }
    }

    @Test func everyAttributeReadGoesThroughOneHelper() throws {
        let calls = try sourceLines().filter { $0.2.contains("backend.attribute(") }
        // F057: the press read-back has its own single helper (`ReadBackReader.value`).
        #expect(calls.map(\.0) == ["ReadBackReader.swift", "Walker.swift"])
    }

    static let readBackReader = "ReadBack" + "Reader.swift"
    static let readBackGate = "ReadBack." + "mayReadValue("

    /// F057 (ADR 0040, M12): the read-back reads a value at exactly two sites (the target, a static-text
    /// sibling), each directly inside an `if` whose condition is `ReadBack.mayReadValue(...)`.
    @Test func readBackValueReadsAreGatedByMayReadValue() throws {
        let lines = try sourceLines().filter { $0.0 == Self.readBackReader }
        let reads = lines.filter { $0.2.contains(Self.valueCall) }
        #expect(reads.count == 2, "\(reads.map { $0.1 + 1 })")
        let text = lines.map(\.2)
        for read in reads {
            let start = try #require(
                (0...read.1).last { text[$0].trimmingCharacters(in: .whitespaces).hasPrefix("if ") })
            let statement = text[start...read.1].joined(separator: "\n")
            #expect(text[start].contains(Self.readBackGate), "\(statement)")
            #expect(statement.filter { $0 == "{" }.count == 1 && !statement.contains("}"), "\(statement)")
        }
    }

    @Test func valueAttributeNameAppearsOnlyInTheRealBackend() throws {
        let lines = try sourceLines()
        let uses = lines.filter { $0.2.contains(Self.axValueName) }
        // F049: the act path's read-back of the target's value, after the ladder proved it isn't secure.
        // Live map (protocol 1.25): a static text's name is its value; the reader checks role and subrole first
        // and never reads a secure field's or a text field's value (security reviews 2026-12-25).
        #expect(Set(uses.map(\.0)) == [Self.realBackend, "RealAXEditBackend.swift", "RealMapAX.swift"])
        // No other spelling of the value attribute reaches the backend.
        #expect(!lines.contains { $0.2.contains("AXAttr.value") || $0.2.contains("rawValue: \"value\"") })
    }

    @Test func productionTargetHoldsNoFakes() throws {
        for (file, number, text) in try sourceLines() {
            #expect(!text.contains("FakeAX"), "\(file):\(number + 1)")
        }
        let support = AccessPaths.app.appendingPathComponent("Sources/\(Self.testSupport)")
        let names = try AccessPaths.swiftFiles(in: support).map(\.lastPathComponent)
        // F065 adds the AX flag fake.
        // F057 adds the press seam over the fake and its scene; return-smart splits out the select fake.
        #expect(
            names == [
                "FakeAXBackend+Select.swift", "FakeAXBackend.swift", "FakeAXFlagBackend.swift",
                "FakeAXPress.swift",
                "FakeAXTree.swift", "PressScene.swift",
            ])
        for file in try AccessPaths.swiftFiles(in: support) {
            #expect(!(try AccessPaths.read(file)).contains("Real" + "AXBackend"), "\(file.lastPathComponent)")
        }
    }

    /// Splits the manifest into declarations (`.target(`, `.testTarget(`, `.library(`, ...).
    private func declarations() throws -> [(kind: String, text: String)] {
        let manifest = try AccessPaths.read(AccessPaths.app.appendingPathComponent("Package.swift"))
        let kinds = #/\.(target|testTarget|executableTarget|binaryTarget|plugin|macro|library|executable)\(/#
        let starts = manifest.matches(of: kinds)
        return starts.enumerated().map { index, match in
            let end = index + 1 < starts.count ? starts[index + 1].range.lowerBound : manifest.endIndex
            return (String(match.output.1), String(manifest[match.range.lowerBound..<end]))
        }
    }

    @Test func onlyTestTargetsDependOnTestSupport() throws {
        let declared = try declarations()
        #expect(declared.contains { $0.kind == "testTarget" })
        let mentions = declared.filter { $0.text.contains("\"\(Self.testSupport)\"") }
        #expect(!mentions.isEmpty)
        for declaration in mentions {
            let definesIt =
                declaration.kind == "target" && declaration.text.contains("name: \"\(Self.testSupport)\"")
            #expect(declaration.kind == "testTarget" || definesIt, "\(declaration.text)")
        }
        // No product exports it (no library/executable product names it, and none can without `products:`).
        let manifest = try AccessPaths.read(AccessPaths.app.appendingPathComponent("Package.swift"))
        let products = declared.filter { $0.kind == "library" || $0.kind == "executable" }
        #expect(products.allSatisfy { !$0.text.contains(Self.testSupport) })
        if let range = manifest.range(of: "products:") {
            #expect(!manifest[range.lowerBound...].prefix(while: { $0 != "]" }).contains(Self.testSupport))
        }
    }
}
