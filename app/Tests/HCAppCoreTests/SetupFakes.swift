import Foundation

@testable import HCAppCore

/// F154 setup-model test fakes (ModelSetupModelTests): a settable host, locked settings, a failing keychain.
/// A host whose snapshot the test sets (Live can't be reached through the F101 host: it stops an unasked Live).
final class FakeSetupHost: SetupHostControl, @unchecked Sendable {
    private let lock = NSLock()
    private var snapshot = SessionHost.Snapshot(
        phase: .ready, mode: .rehearsal, agentName: nil, unexpectedLive: false)
    private var count = 0

    var setupSnapshot: SessionHost.Snapshot {
        get { lock.withLock { snapshot } }
        set { lock.withLock { snapshot = newValue } }
    }

    var reloads: Int { lock.withLock { count } }

    func reload() { lock.withLock { count += 1 } }
}

final class LockedSettings: SettingsStore, @unchecked Sendable {
    private let lock = NSLock()
    private var values: [String: String] = [:]
    var log: Log?

    func string(forKey key: String) -> String? { lock.withLock { values[key] } }

    func set(_ value: String, forKey key: String) {
        lock.withLock { values[key] = value }
        log?.add("store \(key)")
    }

    var snapshot: [String: String] { lock.withLock { values } }
}

/// A keychain whose add always fails after the delete (ADR 0042 residual risk 3).
final class FailingAddKeychain: KeychainBackend, @unchecked Sendable {
    func accounts(service: String) -> Result<[String], KeychainFailure> {
        .failure(KeychainFailure(status: KeychainCode.itemNotFound))
    }
    func data(service: String, account: String) -> Result<[UInt8], KeychainFailure> {
        .failure(KeychainFailure(status: KeychainCode.itemNotFound))
    }
    func add(service: String, account: String, data: [UInt8]) -> Int32 { -25291 }
    func delete(service: String) -> Int32 { KeychainCode.itemNotFound }
}
