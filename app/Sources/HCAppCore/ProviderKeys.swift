import Foundation

/// F107 (ADR 0042): the providers whose keys the app keeps in the Keychain, named exactly as the brain names them
/// (`hc.core.redact.KEY_PROVIDERS + STT_KEY_PROVIDERS`; contract test G-K4).
public enum KeyProvider: String, CaseIterable, Sendable {
    case anthropic = "anthropic"
    case gemini = "gemini"
    case openai = "openai"
    case openrouter = "openrouter"
    case ollama = "ollama"
    case lmstudio = "lmstudio"
    case vllm = "vllm"
    case whisperCpp = "whisper_cpp"

    /// The generic-password item's service (the item batch B made is `handcuffs-anthropic`).
    public var service: String { "handcuffs-" + rawValue }
    /// The brain's default `key_env` for the provider (routing_config).
    public var envName: String { "HC_" + rawValue.uppercased() + "_KEY" }
}

/// One provider key (stub).
public struct ProviderKey: Sendable, Equatable {
    let bytes: [UInt8]

    static func validated(_ raw: [UInt8]) -> ProviderKey? { nil }

    func withCString<R>(_ body: (UnsafePointer<CChar>) throws -> R) rethrows -> R {
        try body("")
    }
}

/// The keys for one spawn (stub).
public struct KeySet: Sendable, Equatable {
    let keys: [KeyProvider: ProviderKey]

    init(_ keys: [KeyProvider: ProviderKey]) { self.keys = keys }

    public static let empty = KeySet([:])
    public var providers: [KeyProvider] { [] }
}

/// What the store found for one provider; never a value.
public enum KeyStatus: Sendable, Equatable, CustomStringConvertible {
    case present, missing, denied, ambiguous, invalid, locked
    case error(Int32)

    public var description: String { "" }
}
