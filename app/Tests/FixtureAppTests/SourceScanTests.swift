import FixtureKit
import Foundation
import Testing

/// Every Swift file in Sources/FixtureApp. A new file must be added here, so it is scanned.
let scannedViewFiles = [
    "AppKitControls.swift", "Controls.swift", "FixtureApp.swift", "FixtureView.swift", "NotesView.swift",
    "PayWindow.swift", "BuyWindow.swift", "SearchWindow.swift",
    "WebForm.swift",
]

private let accessibilityCall =
    #"(?:\.accessibility(?:Identifier|Label)|setAccessibility(?:Identifier|Label))\("#

/// Returns the argument of every accessibility id/label call, up to the matching parenthesis.
func accessibilityArguments(in source: String) throws -> [String] {
    let regex = try NSRegularExpression(pattern: accessibilityCall)
    let range = NSRange(source.startIndex..., in: source)
    return regex.matches(in: source, range: range).compactMap { match in
        guard let start = Range(match.range, in: source)?.upperBound else { return nil }
        var depth = 1
        var index = start
        while index < source.endIndex {
            if source[index] == "(" { depth += 1 }
            if source[index] == ")" {
                depth -= 1
                if depth == 0 { return String(source[start..<index]) }
            }
            index = source.index(after: index)
        }
        return nil
    }
}

/// A catalog reference: `FixtureCatalog.name.id|label`, `FixtureCatalog.row(expr).id|label`,
/// or a ternary whose branches are both catalog references.
func isCatalogReference(_ argument: String) -> Bool {
    let trimmed = argument.trimmingCharacters(in: .whitespacesAndNewlines)
    if trimmed.contains("\"") { return false }
    if let question = trimmed.firstIndex(of: "?"), let colon = trimmed.lastIndex(of: ":"), question < colon {
        return isCatalogReference(String(trimmed[trimmed.index(after: question)..<colon]))
            && isCatalogReference(String(trimmed[trimmed.index(after: colon)...]))
    }
    let pattern = #"^FixtureCatalog\.(?:[a-zA-Z]+|row\([a-zA-Z.]+\))\.(?:id|label)$"#
    return trimmed.range(of: pattern, options: .regularExpression) != nil
}

/// Catalog property names used as identifiers, e.g. `FixtureCatalog.increment.id` → `increment`.
private func identifierNames(in source: String) throws -> [String] {
    let regex = try NSRegularExpression(pattern: #"FixtureCatalog\.([a-zA-Z]+)\.id\b"#)
    return try accessibilityArguments(in: source).flatMap { argument in
        let range = NSRange(argument.startIndex..., in: argument)
        return regex.matches(in: argument, range: range).compactMap {
            Range($0.range(at: 1), in: argument).map { String(argument[$0]) }
        }
    }
}

@Test func scanListCoversEveryFileInTheTarget() throws {
    let names = try SourcePaths.swiftFiles(in: SourcePaths.fixtureApp).map(\.lastPathComponent)
    #expect(names == scannedViewFiles.sorted(), "add new files to scannedViewFiles")
}

@Test func everyIdAndLabelIsACatalogReference() throws {
    var total = 0
    for name in scannedViewFiles {
        for argument in try accessibilityArguments(in: SourcePaths.read(fixtureFile: name)) {
            total += 1
            #expect(isCatalogReference(argument), "\(name): \(argument)")
        }
    }
    #expect(total >= 2 * FixtureCatalog.named.filter { $0.1.kind != .webInput }.count)
}

@Test func everyNonWebElementIsReferencedExactlyOnce() throws {
    var counts: [String: Int] = [:]
    for name in scannedViewFiles {
        for property in try identifierNames(in: SourcePaths.read(fixtureFile: name)) {
            counts[property, default: 0] += 1
        }
    }
    for (property, element) in FixtureCatalog.named where element.kind != .webInput {
        #expect(counts[property] == 1, "\(property) (\(element.id)) used \(counts[property] ?? 0) times")
    }
    let known = Set(FixtureCatalog.named.filter { $0.1.kind != .webInput }.map(\.0))
    #expect(Set(counts.keys).isSubset(of: known), "\(counts.keys)")
}

@Test func scannerRejectsLiterals() throws {
    #expect(!isCatalogReference(#""fx.increment""#))
    #expect(!isCatalogReference("someVariable"))
    #expect(!isCatalogReference(#"FixtureCatalog.increment.id + "x""#))
    #expect(!isCatalogReference("model.flag ? FixtureCatalog.rename.id : other"))
    #expect(isCatalogReference("FixtureCatalog.increment.id"))
    #expect(isCatalogReference("FixtureCatalog.row(row.number).label"))
    #expect(isCatalogReference("model.isRenamed ? FixtureCatalog.renamed.id : FixtureCatalog.rename.id"))
    #expect(try accessibilityArguments(in: #"x.accessibilityIdentifier(f(a).id)"#) == ["f(a).id"])
    #expect(try accessibilityArguments(in: #"v.setAccessibilityLabel("x")"#) == [#""x""#])
}

@Test func opaqueContainerUsesTheModelFlag() throws {
    #expect(
        try SourcePaths.read(fixtureFile: "FixtureView.swift").contains(
            ".accessibilityHidden(model.isOpaque)"))
    let all = try scannedViewFiles.map { try SourcePaths.read(fixtureFile: $0) }.joined()
    #expect(all.components(separatedBy: ".accessibilityHidden(").count == 2, "one hidden container only")
}

@Test func sizePickerLabelCannotEscapeOpaque() throws {
    // The menu Picker's own label stayed in the AX tree under --opaque (the container's .accessibilityHidden
    // did not reach it), so the Picker hides its label and a plain Text draws it instead.
    let source = try SourcePaths.read(fixtureFile: "FixtureView.swift")
    let picker = try #require(source.range(of: "Picker(selection: $model.selection)"))
    let tail = source[picker.upperBound...]
    let labelsHidden = try #require(tail.range(of: ".labelsHidden()"))
    let nextView = tail.range(of: "\n    private var ")?.lowerBound ?? tail.endIndex
    #expect(labelsHidden.upperBound <= nextView, ".labelsHidden() must be on the Size picker")
    #expect(source.contains("Text(FixtureCatalog.size.label)"))
}

@Test func noPreviewsAnywhere() throws {
    for dir in ["FixtureApp", "FixtureKit"] {
        for file in try SourcePaths.swiftFiles(in: SourcePaths.sources.appendingPathComponent(dir)) {
            #expect(!(try SourcePaths.read(file)).contains("#Preview"), "\(file.lastPathComponent)")
        }
    }
}

@Test func fixtureKitImportsFoundationAndObservationOnly() throws {
    let allowed = ["import Foundation", "import Observation"]
    for file in try SourcePaths.swiftFiles(in: SourcePaths.sources.appendingPathComponent("FixtureKit")) {
        let lines = try SourcePaths.read(file).split(separator: "\n").map(String.init)
        for line in lines where line.contains("import ") {
            #expect(allowed.contains(line), "\(file.lastPathComponent): \(line)")
        }
    }
}

@Test func fixtureAndClientTargetsDoNotImportEachOther() throws {
    let dirs = try FileManager.default.contentsOfDirectory(atPath: SourcePaths.sources.path)
    for dir in dirs {
        let forbidden = dir.hasPrefix("HC") ? "import Fixture" : dir.hasPrefix("Fixture") ? "import HC" : nil
        guard let forbidden else { continue }
        for file in try SourcePaths.swiftFiles(in: SourcePaths.sources.appendingPathComponent(dir)) {
            #expect(!(try SourcePaths.read(file)).contains(forbidden), "\(dir)/\(file.lastPathComponent)")
        }
    }
    let manifest = try SourcePaths.read(SourcePaths.appRoot.appendingPathComponent("Package.swift"))
    let fixtureLines = manifest.split(separator: "\n").filter { $0.contains("Fixture") }
    #expect(fixtureLines.allSatisfy { !$0.contains("\"HC") }, "fixture targets must not depend on HC targets")
}
