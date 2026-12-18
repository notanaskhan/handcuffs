import Dispatch
import Foundation

@testable import HCAppCore

/// F107 test fakes (docs/sprints/F107.md § 5, Rev 2 R1): an in-memory keychain, scripted key sources and a canary
/// maker. No test ever touches the real keychain (G-K5): only `FakeKeychain` stands behind `KeyStore` here.
final class FakeKeychain: KeychainBackend, @unchecked Sendable {
    struct Item: Equatable {
        let service: String
        let account: String
        var data: [UInt8]
    }

    private let lock = NSLock()
    private var items: [Item] = []
    private var calls: [String] = []
    private var inFlight = 0
    private var maxInFlight = 0
    private var onMain = 0
    /// A status to answer for a service's next count / data calls (one-shot per entry), instead of the items.
    private var countFailures: [String: [Int32]] = [:]
    private var dataFailures: [String: [Int32]] = [:]
    /// Called inside every backend call (the blocking test holds it here).
    var during: (@Sendable () -> Void)?

    init(_ items: [Item] = []) { self.items = items }

    func put(_ service: String, account: String = "tester", _ value: String) {
        lock.withLock { items.append(Item(service: service, account: account, data: Array(value.utf8))) }
    }

    func failCount(_ service: String, _ status: Int32) {
        lock.withLock { countFailures[service, default: []].append(status) }
    }

    func failData(_ service: String, _ status: Int32) {
        lock.withLock { dataFailures[service, default: []].append(status) }
    }

    var log: [String] { lock.withLock { calls } }
    var all: [Item] { lock.withLock { items } }
    var overlapped: Bool { lock.withLock { maxInFlight > 1 } }
    var mainThreadCalls: Int { lock.withLock { onMain } }
    func clearLog() { lock.withLock { calls.removeAll() } }

    private func enter(_ call: String) {
        lock.withLock {
            calls.append(call)
            inFlight += 1
            maxInFlight = max(maxInFlight, inFlight)
            if Thread.isMainThread { onMain += 1 }
        }
        during?()
    }

    private func leave() { lock.withLock { inFlight -= 1 } }

    func accounts(service: String) -> Result<[String], KeychainFailure> {
        enter("count \(service)")
        defer { leave() }
        return lock.withLock {
            if var queued = countFailures[service], !queued.isEmpty {
                let status = queued.removeFirst()
                countFailures[service] = queued
                return .failure(KeychainFailure(status: status))
            }
            let found = items.filter { $0.service == service }.map(\.account)
            return found.isEmpty
                ? .failure(KeychainFailure(status: KeychainCode.itemNotFound)) : .success(found)
        }
    }

    func data(service: String, account: String) -> Result<[UInt8], KeychainFailure> {
        enter("read \(service) \(account)")
        defer { leave() }
        return lock.withLock {
            if var queued = dataFailures[service], !queued.isEmpty {
                let status = queued.removeFirst()
                dataFailures[service] = queued
                return .failure(KeychainFailure(status: status))
            }
            guard let item = items.first(where: { $0.service == service && $0.account == account }) else {
                return .failure(KeychainFailure(status: KeychainCode.itemNotFound))
            }
            return .success(item.data)
        }
    }

    func add(service: String, account: String, data: [UInt8]) -> Int32 {
        enter("add \(service) \(account)")
        defer { leave() }
        return lock.withLock {
            if items.contains(where: { $0.service == service && $0.account == account }) {
                return KeychainCode.duplicateItem
            }
            items.append(Item(service: service, account: account, data: data))
            return KeychainCode.success
        }
    }

    func delete(service: String) -> Int32 {
        enter("delete \(service)")
        defer { leave() }
        return lock.withLock {
            let before = items.count
            items.removeAll { $0.service == service }
            return items.count == before ? KeychainCode.itemNotFound : KeychainCode.success
        }
    }
}

/// A key source whose load completes only when the test says so (R5).
final class ManualKeySource: KeySource, @unchecked Sendable {
    private let lock = NSLock()
    private var waiting: [@Sendable (KeySet) -> Void] = []
    let delivery: KeyDelivery

    init(delivery: KeyDelivery = .inline) { self.delivery = delivery }

    func load(_ done: @escaping @Sendable (KeySet) -> Void) {
        lock.withLock {
            waiting.append(done)
            history.append(done)
        }
    }

    var loads: Int { lock.withLock { history.count } }
    private var completed = 0
    private var history: [@Sendable (KeySet) -> Void] = []

    /// Calls load number `index`'s completion again (a duplicate or a stale callback).
    func replay(_ index: Int, _ keys: KeySet) {
        let done = lock.withLock { history[index] }
        done(keys)
    }

    /// Completes the oldest pending load.
    func complete(_ keys: KeySet) {
        let done = lock.withLock { () -> (@Sendable (KeySet) -> Void)? in
            guard !waiting.isEmpty else { return nil }
            completed += 1
            return waiting.removeFirst()
        }
        done?(keys)
    }
}

/// Loads through a real `KeyStore` over a `FakeKeychain`, completing inline (the host's synchronous tests).
struct StoreKeySource: KeySource {
    let store: KeyStore
    var delivery: KeyDelivery { .inline }

    func load(_ done: @escaping @Sendable (KeySet) -> Void) {
        let store = store
        let result = DispatchQueue(label: "test.keys").sync { store.loadAll() }
        done(result.keys)
    }
}

/// Completes on its own queue (R5: the host must hop to its queue).
final class ForeignQueueKeySource: KeySource, @unchecked Sendable {
    let keys: KeySet
    let queue = DispatchQueue(label: "test.foreign")
    var delivery: KeyDelivery { .anyQueue }

    init(keys: KeySet) { self.keys = keys }

    func load(_ done: @escaping @Sendable (KeySet) -> Void) {
        let keys = keys
        queue.async { done(keys) }
    }
}

enum Canary {
    /// Not a provider key shape (R8): 8+ printable characters, no `sk-`/`AIza` prefix; fresh per call.
    static func make() -> String {
        let alphabet = Array("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789")
        return "hcF107canary" + String((0..<24).map { _ in alphabet.randomElement()! })
    }

    static func key(_ value: String) -> ProviderKey { ProviderKey.validated(Array(value.utf8))! }

    static func keys(_ pairs: [KeyProvider: String]) -> KeySet {
        KeySet(pairs.mapValues { key($0) })
    }
}

/// The env a spec would give the brain, decoded from the one reveal path (R6: tests use `withEnvp`).
func spawnedEnv(_ spec: SessionSpec) -> [String: String] {
    spec.env.withEnvp { envp in
        var out: [String: String] = [:]
        for pointer in envp {
            guard let pointer else { continue }
            let line = String(cString: pointer)
            let parts = line.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            out[String(parts[0])] = parts.count > 1 ? String(parts[1]) : ""
        }
        return out
    }
}

/// Runs `body` off the main thread (KeyStore refuses main, R4).
func offMain<T: Sendable>(_ body: @escaping @Sendable () -> T) -> T {
    DispatchQueue(label: "test.offmain").sync { body() }
}
