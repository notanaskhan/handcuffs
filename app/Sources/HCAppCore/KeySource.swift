import Dispatch
import Foundation

/// F107 (stub).
public enum KeyDelivery: Sendable, Equatable {
    case inline
    case anyQueue
}

public protocol KeySource: Sendable {
    var delivery: KeyDelivery { get }
    func load(_ done: @escaping @Sendable (KeySet) -> Void)
}

public struct NoKeys: KeySource {
    public init() {}
    public var delivery: KeyDelivery { .inline }
    public func load(_ done: @escaping @Sendable (KeySet) -> Void) { done(.empty) }
}

public final class KeychainKeySource: KeySource, @unchecked Sendable {
    let store: KeyStore

    public init(store: KeyStore) { self.store = store }

    public var delivery: KeyDelivery { .inline }
    public func load(_ done: @escaping @Sendable (KeySet) -> Void) { done(.empty) }
}
