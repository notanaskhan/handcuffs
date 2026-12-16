import Foundation

/// Repo paths from this file's location (app/Tests/HCProtocolTests/TestSupport.swift), not the cwd.
enum Repo {
    static let root = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    static let fixtures = root.appendingPathComponent("protocol/fixtures")
    static let schema = root.appendingPathComponent("protocol/schema")

    /// Sorted `*.json` files in a fixture directory (enumerated, never listed by hand).
    static func fixtures(_ relative: String) -> [URL] {
        let directory = fixtures.appendingPathComponent(relative)
        let names = (try? FileManager.default.contentsOfDirectory(atPath: directory.path)) ?? []
        return names.filter { $0.hasSuffix(".json") }.sorted().map { directory.appendingPathComponent($0) }
    }

    static func data(_ url: URL) -> Data {
        (try? Data(contentsOf: url)) ?? Data()
    }

    static func stem(_ url: URL) -> String {
        url.deletingPathExtension().lastPathComponent
    }

    /// `act--press` → `act`.
    static func typeName(_ url: URL) -> String {
        stem(url).components(separatedBy: "--")[0]
    }
}

extension Data {
    init(json text: String) {
        self = Data(text.utf8)
    }
}
