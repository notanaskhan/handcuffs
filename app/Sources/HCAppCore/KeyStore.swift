import Foundation

/// F107 (stub).
public final class KeyStore: @unchecked Sendable {
    public struct Loaded: Sendable {
        public let keys: KeySet
        public let statuses: [KeyProvider: KeyStatus]
    }

    let backend: KeychainBackend
    let account: String

    public init(backend: KeychainBackend, account: String = NSUserName()) {
        self.backend = backend
        self.account = account
    }

    public func set(_ provider: KeyProvider, value: String) -> KeyStatus { .missing }
    func read(_ provider: KeyProvider) -> (ProviderKey?, KeyStatus) { (nil, .missing) }
    public func delete(_ provider: KeyProvider) -> KeyStatus { .missing }
    public func status(_ provider: KeyProvider) -> KeyStatus { .missing }
    public func loadAll() -> Loaded { Loaded(keys: .empty, statuses: [:]) }
    public func resetDenials() {}
}
