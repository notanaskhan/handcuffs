/// F154 (docs/sprints/F154.md § 0.1, § 0.3, § 0.5): one planner choice — a catalog provider, a model and an
/// optional address — validated so that what `RoutingRender` writes is always accepted by the brain's strict
/// loader, and labelled as the brain labels it ("custom host" for any host other than the provider's usual one).
public enum SetupRefusal: Error, Sendable, Equatable {
    case unknownProvider
    case modelNotOffered
    case modelInvalid
    case address(AddressRefusal)

    /// The reason's name in tests/golden/routing_setup/refused.json.
    public var reasonName: String {
        switch self {
        case .unknownProvider: "unknownProvider"
        case .modelNotOffered: "modelNotOffered"
        case .modelInvalid: "modelInvalid"
        case .address(let refusal): refusal.rawValue
        }
    }
}

/// The brain's model rule (`hc.telemetry.timing._MODEL` and `_KEY_LIKE`), plus `.`/`..` refused.
public enum ModelRules {
    static let characters = Set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/-")
    static let keyPrefixes = ["sk-", "aiza", "xoxa-", "xoxb-", "xoxp-", "ghp_"]

    public static func localModelOK(_ model: String) -> Bool {
        guard (1...100).contains(model.count), model.allSatisfy({ characters.contains($0) }) else {
            return false
        }
        guard !model.contains("//"), model != ".", model != ".." else { return false }
        let lower = model.lowercased()
        if keyPrefixes.contains(where: { lower.contains($0) }) { return false }
        var run = 0
        for character in model {
            run = character.isASCII && (character.isLetter || character.isNumber) ? run + 1 : 0
            if run >= 32 { return false }
        }
        return true
    }
}

public struct ModelChoice: Sendable, Equatable {
    public let provider: CatalogProvider
    public let model: String
    /// nil: the provider's usual endpoint (no `base_url` line is written).
    public let address: SetupAddress?

    init(provider: CatalogProvider, model: String, address: SetupAddress?) {
        self.provider = provider
        self.model = model
        self.address = address
    }

    public static func make(provider id: String, model: String, address: String) -> Result<
        ModelChoice, SetupRefusal
    > {
        guard let provider = ModelCatalog.provider(id) else { return .failure(.unknownProvider) }
        switch provider.access {
        case .apiKey: guard provider.models.contains(model) else { return .failure(.modelNotOffered) }
        case .local: guard ModelRules.localModelOK(model) else { return .failure(.modelInvalid) }
        }
        let typed = address.trimmingCharacters(in: [" ", "\t"])
        guard !typed.isEmpty else {
            return .success(ModelChoice(provider: provider, model: model, address: nil))
        }
        switch SetupAddress.normalise(typed) {
        case .failure(let refusal): return .failure(.address(refusal))
        case .success(let normalised):
            let usual = normalised.url == provider.defaultURL  // a typed usual endpoint writes nothing
            return .success(ModelChoice(provider: provider, model: model, address: usual ? nil : normalised))
        }
    }

    /// The brain's `_usual_host`: a cloud provider's https default host with no port; any local host for a
    /// local provider. Anything else needs `allow_custom_host = true` and is labelled "custom host".
    public var customHost: Bool {
        guard let address else { return false }
        switch provider.access {
        case .apiKey:
            return !(address.scheme == "https" && address.host == provider.defaultHost && address.port == nil)
        case .local: return !address.isLocal
        }
    }

    /// The ASCII host prompts and keys go to.
    public var host: String { address?.host ?? provider.defaultHost }

    /// "custom host: <host>", "runs on this Mac (<host>)", or nil for a cloud provider's usual host.
    public var hostLabel: String? {
        if customHost { return AppText.customHost(host) }
        return provider.access == .local ? AppText.runsHere(host) : nil
    }
}
