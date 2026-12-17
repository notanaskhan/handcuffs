import Foundation
import Security

/// F107 (docs/sprints/F107.md § 0.1–0.3; ADR 0042): the real keychain. The only file in the app targets that
/// imports Security (G-K1); built only in HCMenuBar/AppDelegate.swift and never by a test (G-K5).
///
/// - File-based login keychain through the SecItem API (TN3137: the default on macOS; the data protection
///   keychain needs entitlements authorized by a provisioning profile, which an ad-hoc or self-signed build can't
///   have). Never `kSecUseDataProtectionKeychain`, `kSecAttrSynchronizable` (never iCloud), `kSecAttrAccessGroup`
///   or `kSecAttrAccess`: an added item gets the default access, whose decrypt entry trusts only this app.
/// - SecItemAdd / SecItemCopyMatching / SecItemDelete (macOS 10.6+) block the calling thread; `KeyStore` calls
///   this only on its own serial queue, never on main.
/// Docs checked 2026-12-18 (macOS 27.3 SDK headers; links in ADR 0042).
public struct RealKeychain: KeychainBackend {
    public init() {}

    public func accounts(service: String) -> Result<[String], KeychainFailure> {
        var result: CFTypeRef?
        let status = SecItemCopyMatching(
            KeychainDictionaries.build(.count(service: service)) as CFDictionary, &result)
        guard status == errSecSuccess else { return .failure(KeychainFailure(status: status)) }
        guard let items = result as? [[String: Any]] else {
            return .failure(KeychainFailure(status: errSecDecode))
        }
        var accounts: [String] = []
        for item in items {
            guard let account = item[kSecAttrAccount as String] as? String else {
                return .failure(KeychainFailure(status: errSecDecode))
            }
            accounts.append(account)
        }
        return .success(accounts)
    }

    public func data(service: String, account: String) -> Result<[UInt8], KeychainFailure> {
        var result: CFTypeRef?
        let query = KeychainDictionaries.build(.read(service: service, account: account))
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess else { return .failure(KeychainFailure(status: status)) }
        guard let data = result as? Data else { return .failure(KeychainFailure(status: errSecDecode)) }
        return .success([UInt8](data))
    }

    public func add(service: String, account: String, data: [UInt8]) -> Int32 {
        SecItemAdd(
            KeychainDictionaries.build(.add(service: service, account: account, data: data)) as CFDictionary,
            nil)
    }

    public func delete(service: String) -> Int32 {
        SecItemDelete(KeychainDictionaries.build(.delete(service: service)) as CFDictionary)
    }
}

/// The exact SecItem dictionaries (pure; KeychainQueryTests checks every key and value).
enum KeychainDictionaries {
    static func build(_ query: KeychainQuery) -> [String: Any] {
        var out: [String: Any] = [kSecClass as String: kSecClassGenericPassword as String]
        switch query {
        case .count(let service):
            out[kSecAttrService as String] = service
            out[kSecReturnAttributes as String] = true
            out[kSecMatchLimit as String] = kSecMatchLimitAll as String
        case .read(let service, let account):
            out[kSecAttrService as String] = service
            out[kSecAttrAccount as String] = account
            out[kSecReturnData as String] = true
            out[kSecMatchLimit as String] = kSecMatchLimitOne as String
        case .add(let service, let account, let data):
            out[kSecAttrService as String] = service
            out[kSecAttrAccount as String] = account
            out[kSecValueData as String] = Data(data)
        case .delete(let service):
            out[kSecAttrService as String] = service
        }
        return out
    }

    /// `KeychainCode` (which HCAppCore uses without importing Security) equals the SDK's constants.
    static let codesMatchSDK =
        KeychainCode.success == errSecSuccess && KeychainCode.itemNotFound == errSecItemNotFound
        && KeychainCode.duplicateItem == errSecDuplicateItem && KeychainCode.authFailed == errSecAuthFailed
        && KeychainCode.userCanceled == errSecUserCanceled
        && KeychainCode.interactionNotAllowed == errSecInteractionNotAllowed
}
