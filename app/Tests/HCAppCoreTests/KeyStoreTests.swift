import Dispatch
import Foundation
import Testing

@testable import HCAppCore

/// F107 test step 1 and R4/R11 (docs/sprints/F107.md): the key store over a fake keychain. Never the real one.
@Suite struct KeyStoreTests {
    static func store(_ keychain: FakeKeychain) -> KeyStore { KeyStore(backend: keychain, account: "tester") }

    func value(_ store: KeyStore, _ provider: KeyProvider) -> (String?, KeyStatus) {
        offMain {
            let (key, status) = store.read(provider)
            return (key.map { k in k.withCString { String(cString: $0) } }, status)
        }
    }

    // --- step 1: round trip per provider -------------------------------------------------------------------

    @Test(arguments: KeyProvider.allCases)
    func roundTripPerProvider(_ provider: KeyProvider) {
        let keychain = FakeKeychain()
        let store = Self.store(keychain)
        let first = Canary.make()
        #expect(offMain { store.set(provider, value: first) } == .present)
        #expect(value(store, provider) == (first, .present))
        #expect(keychain.all.map(\.service) == ["handcuffs-\(provider.rawValue)"])
        let second = Canary.make()  // rotation: one item, the new value
        #expect(offMain { store.set(provider, value: second) } == .present)
        #expect(value(store, provider) == (second, .present))
        #expect(keychain.all.count == 1)
        #expect(offMain { store.delete(provider) } == .missing)
        #expect(value(store, provider) == (nil, .missing))
        #expect(keychain.all.isEmpty)
    }

    @Test func serviceAndEnvNamesArePinned() {
        let expected: [(String, String, String)] = [
            ("anthropic", "handcuffs-anthropic", "HC_ANTHROPIC_KEY"),
            ("gemini", "handcuffs-gemini", "HC_GEMINI_KEY"), ("openai", "handcuffs-openai", "HC_OPENAI_KEY"),
            ("openrouter", "handcuffs-openrouter", "HC_OPENROUTER_KEY"),
            ("ollama", "handcuffs-ollama", "HC_OLLAMA_KEY"),
            ("lmstudio", "handcuffs-lmstudio", "HC_LMSTUDIO_KEY"),
            ("vllm", "handcuffs-vllm", "HC_VLLM_KEY"),
            ("whisper_cpp", "handcuffs-whisper_cpp", "HC_WHISPER_CPP_KEY"),
            ("deepgram", "handcuffs-deepgram", "HC_DEEPGRAM_KEY"),  // ADR 0088
        ]
        #expect(
            KeyProvider.allCases.map { ($0.rawValue, $0.service, $0.envName) }.elementsEqual(expected) {
                $0 == $1
            })
    }

    @Test func setIsDeleteThenAddNeverUpdate() {
        let keychain = FakeKeychain()
        keychain.put("handcuffs-anthropic", account: "someone-else", "old-value-123")
        let store = Self.store(keychain)
        #expect(offMain { store.set(.anthropic, value: Canary.make()) } == .present)
        let writes = keychain.log.filter { !$0.hasPrefix("count") && !$0.hasPrefix("read") }
        #expect(writes.first == "delete handcuffs-anthropic")
        #expect(writes.last == "add handcuffs-anthropic tester")
        #expect(keychain.all.map(\.account) == ["tester"])  // the foreign item (and its ACL) is gone
    }

    // --- the human's item and ambiguity (§ 0.2) ------------------------------------------------------------

    @Test func readsTheHumansItemWhateverItsAccount() {
        let keychain = FakeKeychain()
        let canary = Canary.make()
        keychain.put("handcuffs-anthropic", account: "testuser", canary)
        let store = Self.store(keychain)
        #expect(value(store, .anthropic) == (canary, .present))
        #expect(keychain.log == ["count handcuffs-anthropic", "read handcuffs-anthropic testuser"])
    }

    @Test func twoItemsForOneServiceInjectNothing() {
        let keychain = FakeKeychain()
        keychain.put("handcuffs-anthropic", account: "a", Canary.make())
        keychain.put("handcuffs-anthropic", account: "b", Canary.make())
        let store = Self.store(keychain)
        #expect(value(store, .anthropic) == (nil, .ambiguous))
        #expect(!keychain.log.contains { $0.hasPrefix("read") })  // never "pick the first"
    }

    @Test func theDataReadUsesTheCountedAccount() {  // mutant 22 (TOCTOU: by service and account)
        let keychain = FakeKeychain()
        keychain.put("handcuffs-openai", account: "counted", "counted-value-1")
        let store = Self.store(keychain)
        #expect(value(store, .openai) == ("counted-value-1", .present))
        #expect(keychain.log.last == "read handcuffs-openai counted")
    }

    // --- validation (§ 0.4, K8) ----------------------------------------------------------------------------

    @Test(arguments: [
        "1234567", "abc def-ghij", "abcdefgh\0ij", "abcd\nefghij", String(repeating: "k", count: 4097),
        "kéy-123456",
    ])
    func invalidValuesAreRefused(_ bad: String) {
        let keychain = FakeKeychain()
        let store = Self.store(keychain)
        #expect(offMain { store.set(.gemini, value: bad) } == .invalid)
        #expect(keychain.all.isEmpty)
        keychain.put("handcuffs-gemini", bad)  // the same value made outside the app
        #expect(value(store, .gemini) == (nil, .invalid))
    }

    @Test func nonUTF8BytesAreInvalid() {
        #expect(ProviderKey.validated([0x61, 0x62, 0x63, 0x64, 0x65, 0x66, 0x67, 0xff]) == nil)
    }

    @Test func pasteWhitespaceAtTheEndsIsTrimmedNeverInside() {  // mutant 25
        #expect(ProviderKey.validated(Array("  \tabcdefgh-123\r\n".utf8)) == Canary.key("abcdefgh-123"))
        #expect(ProviderKey.validated(Array("ab cd-efgh-123".utf8)) == nil)
        #expect(ProviderKey.validated(Array(String(repeating: "k", count: 4096).utf8)) != nil)
        #expect(ProviderKey.validated(Array("12345678".utf8)) != nil)
    }

    // --- statuses and the denial memo (R11) ---------------------------------------------------------------

    @Test func deniedIsRememberedWithoutAnotherPromptUntilReset() {
        let keychain = FakeKeychain()
        keychain.put("handcuffs-anthropic", Canary.make())
        keychain.failData("handcuffs-anthropic", KeychainCode.userCanceled)
        let store = Self.store(keychain)
        #expect(value(store, .anthropic).1 == .denied)
        keychain.clearLog()
        #expect(value(store, .anthropic).1 == .denied)
        #expect(keychain.log.isEmpty)  // no second prompt in this app run
        offMain { store.resetDenials() }
        #expect(value(store, .anthropic).1 == .present)
    }

    @Test func authFailedIsADenialAndSetClearsIt() {
        let keychain = FakeKeychain()
        keychain.put("handcuffs-vllm", Canary.make())
        keychain.failData("handcuffs-vllm", KeychainCode.authFailed)
        let store = Self.store(keychain)
        #expect(value(store, .vllm).1 == .denied)
        let fresh = Canary.make()
        #expect(offMain { store.set(.vllm, value: fresh) } == .present)
        #expect(value(store, .vllm) == (fresh, .present))
    }

    @Test func aLockedKeychainIsNeverRemembered() {  // mutant 23
        let keychain = FakeKeychain()
        let canary = Canary.make()
        keychain.put("handcuffs-anthropic", canary)
        keychain.failData("handcuffs-anthropic", KeychainCode.interactionNotAllowed)
        let store = Self.store(keychain)
        #expect(value(store, .anthropic) == (nil, .locked))
        #expect(value(store, .anthropic) == (canary, .present))
    }

    @Test func otherStatusesAreErrorsWithTheCodeOnly() {
        let keychain = FakeKeychain()
        keychain.failCount("handcuffs-openrouter", -50)
        let store = Self.store(keychain)
        #expect(value(store, .openrouter) == (nil, .error(-50)))
        #expect(KeyStatus.error(-50).description == "error -50")
        #expect(value(store, .openrouter) == (nil, .missing))  // not remembered
    }

    @Test func loadAllReadsEveryProviderAndKeepsOnlyValidOnes() {
        let keychain = FakeKeychain()
        let anthropic = Canary.make()
        let whisper = Canary.make()
        keychain.put("handcuffs-anthropic", anthropic)
        keychain.put("handcuffs-whisper_cpp", whisper)
        keychain.put("handcuffs-openai", "short")
        let store = Self.store(keychain)
        let loaded = offMain { store.loadAll() }
        #expect(loaded.keys.providers == [.anthropic, .whisperCpp])
        #expect(loaded.keys == Canary.keys([.anthropic: anthropic, .whisperCpp: whisper]))
        #expect(loaded.statuses[.openai] == .invalid && loaded.statuses[.gemini] == .missing)
        #expect(loaded.statuses.count == KeyProvider.allCases.count)
        #expect(offMain { store.status(.anthropic) } == .present)
    }

    // --- R4: one serial queue ------------------------------------------------------------------------------

    @Test func concurrentLoadsAndSetsNeverOverlapAndSeeConsistentValues() {
        let keychain = FakeKeychain()
        let store = Self.store(keychain)
        let values = (0..<4).map { _ in Canary.make() }
        let seen = SeenValues()
        DispatchQueue.concurrentPerform(iterations: 200) { index in
            switch index % 4 {
            case 0: _ = store.set(.anthropic, value: values[index % values.count])
            case 1: _ = store.delete(.anthropic)
            default:
                let loaded = store.loadAll()
                if loaded.keys.providers.contains(.anthropic) {
                    seen.add(
                        spawnedEnv(
                            SessionSpec(
                                brain: BrainLocation(path: "/x"),
                                env: BrainEnvironment(from: [:], keys: loaded.keys)))[
                                "HC_ANTHROPIC_KEY"] ?? "")
                }
            }
        }
        #expect(!keychain.overlapped)
        #expect(seen.all.allSatisfy { values.contains($0) })
        #expect(keychain.mainThreadCalls == 0)
    }
}

final class SeenValues: @unchecked Sendable {
    private let lock = NSLock()
    private var values: [String] = []
    func add(_ value: String) { lock.withLock { values.append(value) } }
    var all: [String] { lock.withLock { values } }
}
