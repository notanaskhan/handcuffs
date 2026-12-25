/// F154 R-A and D2 (docs/sprints/F154.md § 0.4): which provider's key a spawn may get, resolved at every key
/// load on the key source's queue and never cached:
///
/// 1. the choice saved in model setup, only while routing.toml's bytes are still exactly its rendering
///    (security L2: a hand-edit or a delete after the save must not leave a stale key in place): its provider
///    if it is a cloud one, else none;
/// 2. otherwise the routing file's `[planner] provider`, read through the fd checks (`RoutingPeek`) and the
///    strict scanner (`RoutingScan`); a cloud id gives that provider, anything else none;
/// 3. otherwise none.
///
/// At most one model provider, plus Deepgram when the file turns cloud speech on (ADR 0088). The derived
/// provider is never written anywhere (G-S7): it is recomputed each load, and the moment a choice is saved it
/// stops being used.
public enum RoutingSummary: Sendable, Equatable {
    /// No load has said yet (NoKeys, tests).
    case unknown
    case notSetUp
    case saved(provider: String, model: String, customHost: String?)
    case fromFile(provider: String, customHost: Bool)
}

public struct RoutedResolver: Sendable {
    let saved: @Sendable () -> ModelChoice?
    let peek: @Sendable () -> PeekResult

    public init(saved: @escaping @Sendable () -> ModelChoice?, peek: @escaping @Sendable () -> PeekResult) {
        self.saved = saved
        self.peek = peek
    }

    public func resolve() -> (providers: Set<KeyProvider>, summary: RoutingSummary) {
        let (providers, summary, _) = resolveWithSpeech()
        return (providers, summary)
    }

    /// As `resolve`, from the same one read, plus (ADR 0088 security pass) whether the brain would stream
    /// speech (any `key_env`), for the menu's disclosure.
    public func resolveWithSpeech() -> (providers: Set<KeyProvider>, summary: RoutingSummary, streams: Bool) {
        guard case .bytes(let bytes) = peek() else { return ([], .notSetUp, false) }
        let (providers, summary) = Self.resolve(bytes, saved: saved)
        return (providers, summary, RoutingScan.streamsSpeech(bytes))
    }

    static func resolve(_ bytes: [UInt8], saved: () -> ModelChoice?) -> (Set<KeyProvider>, RoutingSummary) {
        if let choice = saved(), RoutingRender.render(choice) == bytes {
            let key = choice.provider.keyProvider.map { Set([$0]) } ?? []
            let custom = choice.customHost ? choice.host : nil
            return (key, .saved(provider: choice.provider.id, model: choice.model, customHost: custom))
        }
        guard let scanned = RoutingScan.planner(bytes), let provider = ModelCatalog.provider(scanned.provider)
        else { return ([], .notSetUp) }
        var key = provider.keyProvider.map { Set([$0]) } ?? []
        if scanned.cloudSpeech { key.insert(.deepgram) }  // ADR 0088: cloud speech's key, from the Keychain
        return (key, .fromFile(provider: scanned.provider, customHost: scanned.customHost))
    }
}
