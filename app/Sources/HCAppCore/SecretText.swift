/// F154 (docs/sprints/F154.md § 0.6, S1, G-S2): the API key typed or pasted into the setup panel. It renders
/// as `<redacted>` everywhere (description, debugDescription, Mirror, dump), is not Codable or Hashable, and
/// has no public way to read it back: its only consumer is `save(into:)`, which hands it to `KeyStore.set`
/// (the Keychain). Swift strings can't be wiped; the value lives only until the field is cleared after a save.
public struct SecretText: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible,
    CustomReflectable
{
    private let text: String

    public init(_ text: String) { self.text = text }

    public static let empty = SecretText("")

    public var isEmpty: Bool { text.isEmpty }

    /// Whether the store would take it (F107 § 0.4: 8–4096 printable ASCII, no inner spaces; ends trimmed).
    public var looksLikeKey: Bool { ProviderKey.validated(Array(text.utf8)) != nil }

    /// Off the main queue only (KeyStore refuses main).
    public func save(into store: KeyStore, for provider: KeyProvider) -> KeyStatus {
        store.set(provider, value: text)
    }

    public var description: String { "<redacted>" }
    public var debugDescription: String { "<redacted>" }
    public var customMirror: Mirror { Mirror(self, children: [], displayStyle: .struct) }
}
