/// F154 R-A and D2 (docs/sprints/F154.md § 0.4): which provider's key a spawn may get, resolved at every key
/// load on the key source's queue and never cached:
///
/// 1. the choice saved in model setup: its provider if it is a cloud one, else none;
/// 2. only with nothing saved: the routing file's `[planner] provider`, read through the fd checks
///    (`RoutingPeek`) and the strict scanner (`RoutingScan`); a cloud id gives that provider, anything else none;
/// 3. otherwise none.
///
/// At most one provider. The derived provider is never written anywhere (G-S7): it is recomputed each load,
/// and the moment a choice is saved it stops being used.
public enum RoutingSummary: Sendable, Equatable {
    /// No load has said yet (NoKeys, tests).
    case unknown
    case notSetUp
    case saved(provider: String, model: String, customHost: String?)
    case fromFile(provider: String)
}

public struct RoutedResolver: Sendable {
    let saved: @Sendable () -> ModelChoice?
    let peek: @Sendable () -> PeekResult

    public init(saved: @escaping @Sendable () -> ModelChoice?, peek: @escaping @Sendable () -> PeekResult) {
        self.saved = saved
        self.peek = peek
    }

    public func resolve() -> (providers: Set<KeyProvider>, summary: RoutingSummary) {
        if let choice = saved() {
            let key = choice.provider.keyProvider.map { Set([$0]) } ?? []
            let custom = choice.customHost ? choice.host : nil
            return (key, .saved(provider: choice.provider.id, model: choice.model, customHost: custom))
        }
        guard case .bytes(let bytes) = peek(), let id = RoutingScan.plannerProvider(bytes),
            let provider = ModelCatalog.provider(id)
        else { return ([], .notSetUp) }
        return (provider.keyProvider.map { Set([$0]) } ?? [], .fromFile(provider: id))
    }
}
