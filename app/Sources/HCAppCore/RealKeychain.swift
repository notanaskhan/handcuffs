import Foundation
import Security

/// F107 (stub).
public struct RealKeychain: KeychainBackend {
    public init() {}

    public func accounts(service: String) -> Result<[String], KeychainFailure> { .success([]) }
    public func data(service: String, account: String) -> Result<[UInt8], KeychainFailure> { .success([]) }
    public func add(service: String, account: String, data: [UInt8]) -> Int32 { 0 }
    public func delete(service: String) -> Int32 { 0 }
}

enum KeychainDictionaries {
    static func build(_ query: KeychainQuery) -> [String: Any] { [:] }
    static let codesMatchSDK = false
}
