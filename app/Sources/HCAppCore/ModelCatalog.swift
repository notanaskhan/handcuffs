/// F154 (docs/sprints/F154.md § 0.1; ADR 0050): the providers model setup offers, and the pinned model ids of
/// the cloud ones. Data only: no number of any kind (speed, price, score, context size) is stored here, so the
/// setup can only ever say "not measured" (G-S4).
///
/// Model ids checked 2026-12-18 against each provider's official model list (links in ADR 0050). Default URLs
/// are the brain's `routing_config.DEFAULT_URLS`, byte for byte.
public enum ModelAccess: String, Sendable, Equatable {
    /// A cloud provider: needs an API key, kept in the Keychain (F107).
    case apiKey
    /// Runs on a server the user runs (by default on this Mac): no key from the app.
    case local
}

public struct CatalogProvider: Sendable, Equatable {
    public let id: String
    public let title: String
    public let access: ModelAccess
    public let defaultURL: String
    public let defaultHost: String
    /// Pinned ids for a cloud provider; empty for a local one (the user types the installed model).
    public let models: [String]

    /// The Keychain item a cloud provider's key lives in; nil for a local provider (never a key).
    public var keyProvider: KeyProvider? { access == .apiKey ? KeyProvider(rawValue: id) : nil }
}

public enum ModelCatalog {
    public static let providers: [CatalogProvider] = [
        CatalogProvider(
            id: "anthropic", title: "Anthropic", access: .apiKey, defaultURL: "https://api.anthropic.com",
            defaultHost: "api.anthropic.com",
            models: ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]),
        CatalogProvider(
            id: "openai", title: "OpenAI", access: .apiKey, defaultURL: "https://api.openai.com/v1",
            defaultHost: "api.openai.com", models: ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"]),
        CatalogProvider(
            id: "gemini", title: "Gemini", access: .apiKey,
            defaultURL: "https://generativelanguage.googleapis.com",
            defaultHost: "generativelanguage.googleapis.com",
            models: ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen"]),
        CatalogProvider(
            id: "openrouter", title: "OpenRouter", access: .apiKey,
            defaultURL: "https://openrouter.ai/api/v1",
            defaultHost: "openrouter.ai", models: ["anthropic/claude-opus-5.5"]),
        CatalogProvider(
            id: "ollama", title: "Ollama", access: .local, defaultURL: "http://localhost:11434/v1",
            defaultHost: "localhost", models: []),
        CatalogProvider(
            id: "lmstudio", title: "LM Studio", access: .local, defaultURL: "http://localhost:1234/v1",
            defaultHost: "localhost", models: []),
        CatalogProvider(
            id: "vllm", title: "vLLM", access: .local, defaultURL: "http://localhost:8000/v1",
            defaultHost: "localhost", models: []),
    ]

    public static func provider(_ id: String) -> CatalogProvider? { providers.first { $0.id == id } }
}
