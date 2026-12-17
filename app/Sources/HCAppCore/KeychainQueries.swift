import Foundation

/// F107 (docs/sprints/F107.md § 0.1–0.3, K7; ADR 0042): the four keychain operations the store uses, as values.
/// `RealKeychain` (the only file that imports Security, G-K1) turns each into its SecItem dictionary; tests use
/// `FakeKeychain`. A query never renders the data it carries.
public enum KeychainQuery: Sendable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable
{
    /// Attributes of every item for a service (no data, so no ACL prompt).
    case count(service: String)
    /// The data of the one item for a service and account.
    case read(service: String, account: String)
    /// A new item with the default ACL (only the calling app is trusted to read it).
    case add(service: String, account: String, data: [UInt8])
    /// Every item for a service.
    case delete(service: String)

    public var description: String {
        switch self {
        case .count(let service): "count " + service
        case .read(let service, _): "read " + service
        case .add(let service, _, _): "add " + service
        case .delete(let service): "delete " + service
        }
    }

    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(self, children: [], displayStyle: .enum) }
}

/// A keychain call's non-success status (OSStatus).
public struct KeychainFailure: Error, Sendable, Equatable {
    public let status: Int32
    public init(status: Int32) { self.status = status }
}

/// The statuses the store tells apart (SecBase.h, macOS 27.3 SDK; `RealKeychain` checks they match the SDK).
public enum KeychainCode {
    public static let success: Int32 = 0
    public static let itemNotFound: Int32 = -25300
    public static let duplicateItem: Int32 = -25299
    public static let authFailed: Int32 = -25293
    public static let userCanceled: Int32 = -128
    public static let interactionNotAllowed: Int32 = -25308
}

/// The keychain as the store sees it. Every call blocks (Apple: don't call SecItem on the main thread); the
/// store calls these only on its own serial queue.
public protocol KeychainBackend: Sendable {
    /// The account of each item for `service`.
    func accounts(service: String) -> Result<[String], KeychainFailure>
    func data(service: String, account: String) -> Result<[UInt8], KeychainFailure>
    func add(service: String, account: String, data: [UInt8]) -> Int32
    func delete(service: String) -> Int32
}
