import Foundation
import Testing

@testable import HCAppCore

/// F154 test steps 1 and 3 (docs/sprints/F154.md § 0.2, § 0.3, § 0.5, § 6.1): every manifest choice renders
/// byte for byte to its golden (which the brain's strict loader accepts: tests/unit/setup), every refused
/// choice is refused with its reason, the shared rule vectors agree with the Python side, and custom hosts are
/// labelled with their ASCII host only.
@Suite struct ModelChoiceTests {
    @Test func everyManifestChoiceRendersItsGoldenByteForByte() throws {
        for entry in try SetupGoldens.manifest() {
            let made = ModelChoice.make(provider: entry.provider, model: entry.model, address: entry.entered)
            guard case .success(let choice) = made else {
                Issue.record("\(entry.name): refused \(made)")
                continue
            }
            #expect(RoutingRender.render(choice) == (try SetupGoldens.golden(entry.name)), "\(entry.name)")
            #expect(choice.customHost == entry.customHost, "\(entry.name)")
            #expect(choice.host == entry.host, "\(entry.name)")
            #expect(choice.address?.url == entry.normalised, "\(entry.name)")
        }
    }

    @Test func theGoldensCoverEveryCatalogChoiceAndNothingElse() throws {
        let catalog = Set(
            ModelCatalog.providers.flatMap { provider in provider.models.map { "\(provider.id) \($0)" } })
        let goldens = Set(try SetupGoldens.manifest().filter(\.catalog).map { "\($0.provider) \($0.model)" })
        #expect(catalog == goldens)
        #expect(
            ModelCatalog.providers.map(\.id) == [
                "anthropic", "openai", "gemini", "openrouter", "ollama", "lmstudio", "vllm",
            ])
        for provider in ModelCatalog.providers {
            #expect((provider.access == .apiKey) == !provider.models.isEmpty, "\(provider.id)")
            #expect((provider.access == .apiKey) == (provider.keyProvider != nil), "\(provider.id)")
        }
    }

    @Test func everyRefusedChoiceIsRefusedWithItsReason() throws {
        for entry in try SetupGoldens.refused() {
            let made = ModelChoice.make(provider: entry.provider, model: entry.model, address: entry.entered)
            guard case .failure(let refusal) = made else {
                Issue.record("accepted: \(entry.provider) \(entry.model) \(entry.entered)")
                continue
            }
            #expect(refusal.reasonName == entry.reason, "\(entry.model) \(entry.entered)")
        }
    }

    @Test func theSharedRuleVectorsAgree() throws {  // item 5
        for vector in try SetupGoldens.vectors() {
            switch vector.kind {
            case "model":
                #expect(ModelRules.localModelOK(vector.value) == vector.accept, "\(vector.value)")
            default:
                let result = SetupAddress.normalise(vector.value)
                switch result {
                case .success(let address):
                    #expect(vector.accept, "accepted \(vector.value)")
                    if let host = vector.host { #expect(address.host == host, "\(vector.value)") }
                case .failure:
                    #expect(!vector.accept, "refused \(vector.value)")
                }
            }
        }
    }

    @Test func aTypedUsualAddressWritesNoCustomHost() throws {  // mutant 42
        let typed = SetupGoldens.choice("anthropic", "claude-opus-5-5", "https://api.anthropic.com")
        #expect(typed.address == nil && !typed.customHost)
        let path = SetupGoldens.choice("openai", "gpt-6-luna", "https://api.openai.com/v1/")
        #expect(path.address?.url == "https://api.openai.com/v1/" && !path.customHost)
        let text = String(decoding: RoutingRender.render(path) ?? [], as: UTF8.self)
        #expect(text.contains("base_url") && !text.contains("allow_custom_host"))
    }

    @Test func hostLabels() {  // step 3, S6
        let cases: [(String, String, String, String?)] = [
            ("anthropic", "claude-opus-5-5", "", nil),
            ("anthropic", "claude-opus-5-5", "http://localhost:8080", "custom host: localhost"),
            ("anthropic", "claude-opus-5-5", "https://proxy.example.com", "custom host: proxy.example.com"),
            ("openai", "gpt-6.2-sol", "https://bücher.example/v1", "custom host: xn--bcher-kva.example"),
            ("anthropic", "claude-opus-5-5", "https://API.Anthropic.com:443", nil),
            (
                "anthropic", "claude-opus-5-5", "https://api.anthropic.com:8443",
                "custom host: api.anthropic.com"
            ),
            ("ollama", "llama3.2:3b", "", "runs on this Mac (localhost)"),
            ("ollama", "llama3.2:3b", "http://[::1]:11434/v1", "runs on this Mac (::1)"),
            ("ollama", "llama3.2:3b", "https://gpu.lan.example/v1", "custom host: gpu.lan.example"),
        ]
        for (provider, model, address, label) in cases {
            let choice = SetupGoldens.choice(provider, model, address)
            #expect(choice.hostLabel == label, "\(address)")
            let rendered = String(decoding: RoutingRender.render(choice) ?? [], as: UTF8.self)
            #expect(rendered.contains("allow_custom_host = true") == choice.customHost, "\(address)")
            #expect(!(choice.hostLabel ?? "").unicodeScalars.contains { !$0.isASCII }, "\(address)")
        }
    }

    @Test func theRendererRefusesAChoiceThatSkippedValidation() {  // mutant 3, S3
        let provider = ModelCatalog.provider("ollama")!
        let forged = ModelChoice(
            provider: provider, model: "x\"\n[planner]\nprovider = \"openai", address: nil)
        #expect(RoutingRender.render(forged) == nil)
        let forgedURL = ModelChoice(
            provider: provider, model: "llama3.2:3b",
            address: SetupAddress(scheme: "https", host: "a\"b", port: nil, path: ""))
        #expect(RoutingRender.render(forgedURL) == nil)
    }

    @Test func theCatalogHasNoNumbers() throws {  // step 4, G-S4
        let file = try AppSources.files(in: ["HCAppCore"]).first { $0.path == "HCAppCore/ModelCatalog.swift" }
        let code = try #require(file?.code)
        for type in [": Int", ": Double", ": Float", ": Decimal", ": UInt", ": CGFloat"] {
            #expect(!code.contains(type), "ModelCatalog declares \(type)")
        }
    }
}
