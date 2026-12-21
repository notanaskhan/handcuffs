import Dispatch
import Foundation

/// F107 (docs/sprints/F107.md § 0.2–0.5, Rev 2 R4/R11; ADR 0042): provider keys in the Keychain, one
/// generic-password item per provider (`handcuffs-<provider>`).
///
/// - Every entry point runs on one private serial queue and refuses the main queue: keychain calls block, and a
///   system prompt may be up. F154 must call `set` and `delete` from a background task.
/// - `read`: an attributes-only count by service (no data, no prompt), then, only for exactly one item, its data
///   by service and that account. More than one item → `ambiguous` (never "pick the first").
/// - `set`: delete every item for the service, then add (never update: an update keeps the old item's ACL).
/// - The denial memo is value-free and memory-only: only a denied or cancelled prompt is remembered (until
///   `resetDenials` or a `set` of that provider); a locked keychain or any other status never is.
public final class KeyStore: @unchecked Sendable {
    public struct Loaded: Sendable {
        public let keys: KeySet
        public let statuses: [KeyProvider: KeyStatus]
    }

    let backend: KeychainBackend
    let account: String
    private let queue = DispatchQueue(label: "dev.handcuffs.keystore")
    private var denied: Set<KeyProvider> = []  // touched only on `queue`

    public init(backend: KeychainBackend, account: String = NSUserName()) {
        self.backend = backend
        self.account = account
    }

    private func serial<T>(_ body: () -> T) -> T {
        dispatchPrecondition(condition: .notOnQueue(.main))
        return queue.sync(execute: body)
    }

    /// Replaces the provider's key with `value` (validated as § 0.4). Clears a remembered denial.
    public func set(_ provider: KeyProvider, value: String) -> KeyStatus {
        serial {
            guard let key = ProviderKey.validated(Array(value.utf8)) else { return .invalid }
            if let failed = deleteAll(provider) { return failed }
            let status = backend.add(service: provider.service, account: account, data: key.bytes)
            guard status == KeychainCode.success else { return .error(status) }
            denied.remove(provider)
            return .present
        }
    }

    /// Removes every item for the provider: `.missing` when none is left.
    public func delete(_ provider: KeyProvider) -> KeyStatus {
        serial { deleteAll(provider) ?? .missing }
    }

    /// The provider's status (reads the item; may prompt like a spawn would).
    public func status(_ provider: KeyProvider) -> KeyStatus { serial { readOne(provider).1 } }

    /// Every provider, as a spawn needs them: the valid keys and every status.
    public func loadAll() -> Loaded {
        serial {
            var keys: [KeyProvider: ProviderKey] = [:]
            var statuses: [KeyProvider: KeyStatus] = [:]
            for provider in KeyProvider.allCases {
                let (key, status) = readOne(provider)
                keys[provider] = key
                statuses[provider] = status
            }
            return Loaded(keys: KeySet(keys), statuses: statuses)
        }
    }

    /// F154 (R-A): only `providers` are read; the others are never queried (no prompt, nothing injected).
    public func loadAll(only providers: Set<KeyProvider>) -> Loaded {
        serial {
            var keys: [KeyProvider: ProviderKey] = [:]
            var statuses: [KeyProvider: KeyStatus] = [:]
            for provider in KeyProvider.allCases where providers.contains(provider) {
                let (key, status) = readOne(provider)
                keys[provider] = key
                statuses[provider] = status
            }
            return Loaded(keys: KeySet(keys), statuses: statuses)
        }
    }

    /// F154 (§ 0.6, item 6–7): whether exactly one item exists, from the attributes-only count. Never reads key
    /// data, so it never asks for the item; it waits behind any read already on the store's queue.
    public func stored(_ provider: KeyProvider) -> KeyPresence {
        serial {
            switch backend.accounts(service: provider.service) {
            case .success(let accounts):
                accounts.count == 1 ? .present : (accounts.isEmpty ? .missing : .ambiguous)
            case .failure(let failure):
                failure.status == KeychainCode.itemNotFound ? .missing : .error(failure.status)
            }
        }
    }

    /// Forgets every remembered denial (F154's "try again").
    public func resetDenials() { serial { denied.removeAll() } }

    func read(_ provider: KeyProvider) -> (ProviderKey?, KeyStatus) { serial { readOne(provider) } }

    // --- on `queue` only ---

    private func readOne(_ provider: KeyProvider) -> (ProviderKey?, KeyStatus) {
        if denied.contains(provider) { return (nil, .denied) }
        let found: [String]
        switch backend.accounts(service: provider.service) {
        case .failure(let failure): return (nil, classify(failure.status, provider))
        case .success(let accounts): found = accounts
        }
        guard found.count == 1 else { return (nil, found.isEmpty ? .missing : .ambiguous) }
        switch backend.data(service: provider.service, account: found[0]) {
        case .failure(let failure): return (nil, classify(failure.status, provider))
        case .success(let bytes):
            guard let key = ProviderKey.validated(bytes) else { return (nil, .invalid) }
            return (key, .present)
        }
    }

    private func classify(_ status: Int32, _ provider: KeyProvider) -> KeyStatus {
        switch status {
        case KeychainCode.itemNotFound: return .missing
        case KeychainCode.authFailed, KeychainCode.userCanceled:
            denied.insert(provider)
            return .denied
        case KeychainCode.interactionNotAllowed: return .locked
        default: return .error(status)
        }
    }

    /// Deletes until none is left (bounded); nil on success, else the failing status.
    private func deleteAll(_ provider: KeyProvider) -> KeyStatus? {
        for _ in 0..<16 {
            let status = backend.delete(service: provider.service)
            if status == KeychainCode.itemNotFound { return nil }
            if status != KeychainCode.success { return .error(status) }
        }
        return .error(KeychainCode.duplicateItem)
    }
}

/// F154: what `stored` found; never a value.
public enum KeyPresence: Sendable, Equatable {
    case present
    case missing
    /// More than one item: not counted as stored (item 7).
    case ambiguous
    case error(Int32)
}
