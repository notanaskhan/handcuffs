import Foundation

/// Paths into the package, found from this file so tests need no bundle or working directory.
enum SourcePaths {
    static let appRoot = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent()  // FixtureAppTests
        .deletingLastPathComponent()  // Tests
        .deletingLastPathComponent()  // app
    static let sources = appRoot.appendingPathComponent("Sources")
    static let fixtureApp = sources.appendingPathComponent("FixtureApp")
    static let elementsDoc = fixtureApp.appendingPathComponent("ELEMENTS.md")
    static let formHTML = fixtureApp.appendingPathComponent("form.html")

    static func read(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }

    static func read(fixtureFile name: String) throws -> String {
        try read(fixtureApp.appendingPathComponent(name))
    }

    static func swiftFiles(in dir: URL) throws -> [URL] {
        let names = try FileManager.default.contentsOfDirectory(atPath: dir.path)
        return names.filter { $0.hasSuffix(".swift") }.sorted().map { dir.appendingPathComponent($0) }
    }
}
