import Foundation

/// F107 (stub): the four keychain operations the store uses, as values.
public enum KeychainQuery: Sendable {
    case count(service: String)
    case read(service: String, account: String)
    case add(service: String, account: String, data: [UInt8])
    case delete(service: String)
}

public struct KeychainFailure: Error, Sendable, Equatable {
    public let status: Int32
    public init(status: Int32) { self.status = status }
}

public enum KeychainCode {
    public static let success: Int32 = 0
    public static let itemNotFound: Int32 = 0
    public static let duplicateItem: Int32 = 0
    public static let authFailed: Int32 = 0
    public static let userCanceled: Int32 = 0
    public static let interactionNotAllowed: Int32 = 0
}

public protocol KeychainBackend: Sendable {
    func accounts(service: String) -> Result<[String], KeychainFailure>
    func data(service: String, account: String) -> Result<[UInt8], KeychainFailure>
    func add(service: String, account: String, data: [UInt8]) -> Int32
    func delete(service: String) -> Int32
}
