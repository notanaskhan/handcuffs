import Foundation

@testable import HCAppCore

/// F154 test support: the shared goldens under tests/golden (the Python tests read the same files).
enum SetupGoldens {
    static let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .appendingPathComponent("../../..").standardizedFileURL
    static let setup = repo.appendingPathComponent("tests/golden/routing_setup")
    static let scan = repo.appendingPathComponent("tests/golden/routing_scan")

    struct Entry: Decodable {
        let name: String
        let provider: String
        let model: String
        let entered: String
        let normalised: String?
        let customHost: Bool
        let host: String
        let catalog: Bool

        enum CodingKeys: String, CodingKey {
            case name, provider, model, entered, normalised, host, catalog
            case customHost = "custom_host"
        }
    }

    struct Refused: Decodable {
        let provider: String
        let model: String
        let entered: String
        let reason: String
    }

    struct Vector: Decodable {
        let kind: String
        let value: String
        let accept: Bool
        let host: String?
    }

    static func json<T: Decodable>(_ type: T.Type, _ url: URL) throws -> T {
        try JSONDecoder().decode(type, from: Data(contentsOf: url))
    }

    static func manifest() throws -> [Entry] {
        try json([Entry].self, setup.appendingPathComponent("manifest.json"))
    }

    static func refused() throws -> [Refused] {
        try json([Refused].self, setup.appendingPathComponent("refused.json"))
    }

    static func vectors() throws -> [Vector] {
        try json([Vector].self, setup.appendingPathComponent("vectors.json"))
    }

    static func golden(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: setup.appendingPathComponent(name + ".toml")))
    }

    static func scanManifest() throws -> [String: String?] {
        try json([String: String?].self, scan.appendingPathComponent("manifest.json"))
    }

    static func scanFile(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: scan.appendingPathComponent(name)))
    }

    static func choice(_ provider: String, _ model: String, _ address: String = "") -> ModelChoice {
        guard case .success(let choice) = ModelChoice.make(provider: provider, model: model, address: address)
        else { fatalError("test choice refused: \(provider) \(model) \(address)") }
        return choice
    }
}
