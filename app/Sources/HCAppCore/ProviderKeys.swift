import Foundation

/// F107 (docs/sprints/F107.md § 0.2; ADR 0042): the providers whose keys the app keeps in the Keychain, named
/// exactly as the brain names them (`hc.core.redact.KEY_PROVIDERS + STT_KEY_PROVIDERS`; contract test G-K4).
public enum KeyProvider: String, CaseIterable, Sendable {
    case anthropic = "anthropic"
    case gemini = "gemini"
    case openai = "openai"
    case openrouter = "openrouter"
    case ollama = "ollama"
    case lmstudio = "lmstudio"
    case vllm = "vllm"
    case whisperCpp = "whisper_cpp"
    /// ADR 0088: Deepgram Flux streaming speech (`[stt] provider = "deepgram"`), the `handcuffs-deepgram` item.
    case deepgram = "deepgram"

    /// The generic-password item's service (the item batch B made is `handcuffs-anthropic`).
    public var service: String { "handcuffs-" + rawValue }
    /// The brain's default `key_env` for the provider (routing_config), which its redactor masks.
    public var envName: String { "HC_" + rawValue.uppercased() + "_KEY" }
}

/// One provider key. It never renders its value (description, debugDescription, Mirror and dump all say
/// `<redacted>`), is not Codable or Hashable, and has no String accessor: its bytes leave only through
/// `withCString`, which only `BrainEnvironment.withEnvp` calls (G-K2).
public struct ProviderKey: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible,
    CustomReflectable
{
    static let minLength = 8  // the brain's redactor masks HC_* values of 8+ characters
    static let maxLength = 4096
    let bytes: [UInt8]

    private init(bytes: [UInt8]) { self.bytes = bytes }

    /// § 0.4, K8: spaces, tabs, CR and LF trimmed at both ends only; then 8...4096 printable ASCII characters
    /// without spaces (the brain's `_KEY_CHARS`). Anything else (a NUL, a space or newline inside, non-ASCII,
    /// not UTF-8) is nil.
    static func validated(_ raw: [UInt8]) -> ProviderKey? {
        let edge: Set<UInt8> = [0x20, 0x09, 0x0d, 0x0a]
        guard let first = raw.firstIndex(where: { !edge.contains($0) }),
            let last = raw.lastIndex(where: { !edge.contains($0) })
        else { return nil }
        let trimmed = Array(raw[first...last])
        guard (minLength...maxLength).contains(trimmed.count),
            trimmed.allSatisfy({ (0x21...0x7e).contains($0) })
        else { return nil }
        return ProviderKey(bytes: trimmed)
    }

    /// Constant-time over equal lengths.
    public static func == (lhs: ProviderKey, rhs: ProviderKey) -> Bool {
        guard lhs.bytes.count == rhs.bytes.count else { return false }
        var diff: UInt8 = 0
        for index in lhs.bytes.indices { diff |= lhs.bytes[index] ^ rhs.bytes[index] }
        return diff == 0
    }

    func withCString<R>(_ body: (UnsafePointer<CChar>) throws -> R) rethrows -> R {
        try (bytes + [0]).withUnsafeBufferPointer { buffer in
            try buffer.withMemoryRebound(to: CChar.self) { try body($0.baseAddress!) }
        }
    }

    public var description: String { "<redacted>" }
    public var debugDescription: String { "<redacted>" }
    public var customMirror: Mirror { Mirror(self, children: [], displayStyle: .struct) }
}

/// The keys for one spawn: at most one per provider. Renders no value.
public struct KeySet: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible,
    CustomReflectable
{
    let keys: [KeyProvider: ProviderKey]
    /// F154: value-free facts about this load (where the routed provider came from, a key problem).
    public let facts: KeyFacts

    init(_ keys: [KeyProvider: ProviderKey], facts: KeyFacts = .none) {
        self.keys = keys
        self.facts = facts
    }

    public static let empty = KeySet([:])

    /// The providers with a key, in `KeyProvider` order (names only).
    public var providers: [KeyProvider] { KeyProvider.allCases.filter { keys[$0] != nil } }

    public var description: String { "KeySet(<redacted>)" }
    public var debugDescription: String { "KeySet(<redacted>)" }
    public var customMirror: Mirror { Mirror(self, children: [], displayStyle: .struct) }
}

/// What the store found for one provider; never a value (§ 0.4).
public enum KeyStatus: Sendable, Equatable, CustomStringConvertible {
    case present
    case missing
    /// The user denied or cancelled the keychain prompt; remembered in memory until relaunch or `resetDenials`.
    case denied
    /// More than one item for the provider's service: nothing is injected.
    case ambiguous
    case invalid
    /// The keychain is locked or can't ask the user now; tried again at the next spawn.
    case locked
    case error(Int32)

    public var description: String {
        switch self {
        case .present: "present"
        case .missing: "missing"
        case .denied: "denied"
        case .ambiguous: "ambiguous"
        case .invalid: "invalid"
        case .locked: "locked"
        case .error(let code): "error " + String(code)
        }
    }
}

/// F154 (docs/sprints/F154.md § 0.7): a problem with the routed provider's key in the last load. Never a value.
public enum KeyIssue: Sendable, Equatable {
    case denied
    case locked
    case ambiguous
    case invalid

    init?(_ status: KeyStatus?) {
        switch status {
        case .denied: self = .denied
        case .locked: self = .locked
        case .ambiguous: self = .ambiguous
        case .invalid: self = .invalid
        default: return nil
        }
    }
}

/// F154: what a key load found besides the keys: the routing summary for the menu and the routed key's issue.
public struct KeyFacts: Sendable, Equatable {
    public var routing: RoutingSummary
    public var issue: KeyIssue?
    /// ADR 0088: routing.toml turns cloud speech on (`[stt] provider = "deepgram"`, `mode = "cloud"`).
    public var cloudSpeech = false

    public init(routing: RoutingSummary, issue: KeyIssue?, cloudSpeech: Bool = false) {
        self.routing = routing
        self.issue = issue
        self.cloudSpeech = cloudSpeech
    }

    public static let none = KeyFacts(routing: .unknown, issue: nil)
}
