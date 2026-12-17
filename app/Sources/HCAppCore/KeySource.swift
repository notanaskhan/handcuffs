import Dispatch
import Foundation

/// F107 (docs/sprints/F107.md § 0.4, Rev 2 R5; ADR 0042): where a tree spawn gets its provider keys.
///
/// `.inline` sources call `done` synchronously inside `load`, on the caller's queue (NoKeys; tests).
/// `.anyQueue` sources call it later on any queue; the host hops back to its own queue before using it.
public enum KeyDelivery: Sendable, Equatable {
    case inline
    case anyQueue
}

public protocol KeySource: Sendable {
    var delivery: KeyDelivery { get }
    /// Loads the keys for one spawn and calls `done` exactly once.
    func load(_ done: @escaping @Sendable (KeySet) -> Void)
}

/// No keys (the host's default, for tests and anything that isn't the app).
public struct NoKeys: KeySource {
    public init() {}
    public var delivery: KeyDelivery { .inline }
    public func load(_ done: @escaping @Sendable (KeySet) -> Void) { done(.empty) }
}

/// The app's source: reads the Keychain at each spawn (never cached), on a background queue, so a blocking
/// keychain call or an open system prompt never holds the main queue (K5).
public final class KeychainKeySource: KeySource, @unchecked Sendable {
    let store: KeyStore
    private let queue = DispatchQueue(label: "dev.handcuffs.keysource", qos: .userInitiated)

    public init(store: KeyStore) { self.store = store }

    public var delivery: KeyDelivery { .anyQueue }

    public func load(_ done: @escaping @Sendable (KeySet) -> Void) {
        let store = store
        queue.async { done(store.loadAll().keys) }
    }
}
