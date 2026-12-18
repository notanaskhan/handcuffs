import Darwin
import Dispatch
import Foundation
import Testing

@testable import HCAppCore

/// F154 R-A, D2, R-B, R-C/D1, item 6–8 (docs/sprints/F154.md § 0.4, § 0.6, § 0.7, § 6.2): only the routed
/// provider's key is read and injected; the saved choice wins over the routing file; the derived provider is
/// never persisted; "Try again" resets denials and reloads (retry in .failed); a pending load shows the
/// waiting line while Stop stays enabled; presence never reads key data and queues behind a pending read.
@Suite struct KeyNarrowingTests {
    static func keychain() -> FakeKeychain {
        let keychain = FakeKeychain()
        for provider in KeyProvider.allCases { keychain.put(provider.service, Canary.make()) }
        return keychain
    }

    /// By default the file on disk is the saved choice's own rendering (what a save leaves behind).
    static func resolver(saved: ModelChoice?, file: PeekResult? = nil) -> RoutedResolver {
        let onDisk = file ?? saved.flatMap(RoutingRender.render).map(PeekResult.bytes) ?? .missing
        return RoutedResolver(saved: { saved }, peek: { onDisk })
    }

    static func load(_ keychain: FakeKeychain, _ resolver: RoutedResolver) -> KeySet {
        let source = KeychainKeySource(
            store: KeyStore(backend: keychain, account: "tester"), routed: resolver)
        let done = DispatchSemaphore(value: 0)
        let box = LockedBox<KeySet>()
        source.load { keys in
            box.set(keys)
            done.signal()
        }
        #expect(done.wait(timeout: .now() + 5) == .success)
        return box.value ?? .empty
    }

    static func env(_ keys: KeySet) -> [String: String] {
        spawnedEnv(
            SessionSpec(brain: BrainLocation(path: "/x"), env: BrainEnvironment(from: [:], keys: keys)))
    }

    @Test func aSavedCloudChoiceReadsAndInjectsOnlyItsProvider() {  // mutant 1
        let keychain = Self.keychain()
        let keys = Self.load(
            keychain, Self.resolver(saved: SetupGoldens.choice("anthropic", "claude-opus-5-5")))
        #expect(keys.providers == [.anthropic])
        #expect(Self.env(keys).keys.filter { $0.hasSuffix("_KEY") } == ["HC_ANTHROPIC_KEY"])
        #expect(keychain.log.allSatisfy { $0.contains("handcuffs-anthropic") })
        #expect(
            keys.facts.routing == .saved(provider: "anthropic", model: "claude-opus-5-5", customHost: nil))
    }

    @Test func aLocalChoiceOrNothingSavedAndNoFileReadsNoKeychainItem() {  // mutant 2
        for resolver in [
            Self.resolver(saved: SetupGoldens.choice("ollama", "llama3.2:3b")),
            Self.resolver(saved: nil),
            Self.resolver(saved: nil, file: .refused(.notOwned)),
            Self.resolver(saved: nil, file: .bytes(Array("[planner]\nprovider = 'mistral'\n".utf8))),
            Self.resolver(saved: nil, file: .bytes(Array("[planner]\nprovider = \"ollama\"\n".utf8))),
        ] {
            let keychain = Self.keychain()
            let keys = Self.load(keychain, resolver)
            #expect(keys.providers.isEmpty && keychain.log.isEmpty)
        }
    }

    @Test func withNoSavedChoiceTheRoutingFileNamesTheProvider() {  // D2
        let keychain = Self.keychain()
        let file = PeekResult.bytes(Array("[planner]\nprovider = \"openai\"\nmodel = \"gpt-6-luna\"\n".utf8))
        let keys = Self.load(keychain, Self.resolver(saved: nil, file: file))
        #expect(keys.providers == [.openai])
        #expect(keychain.log.allSatisfy { $0.contains("handcuffs-openai") })
        #expect(keys.facts.routing == .fromFile(provider: "openai", customHost: false))
    }

    @Test func theSavedChoiceCountsOnlyWhileTheFileIsItsRendering() {  // mutant 36, security L2 (mutant 45)
        let saved = SetupGoldens.choice("gemini", "gemini-4-neon")
        #expect(Self.load(Self.keychain(), Self.resolver(saved: saved)).providers == [.gemini])
        // Hand-edited after the save: the file decides (through the scanner), not the stale choice.
        let edited = PeekResult.bytes(
            Array("[planner]\nprovider = \"openai\"\nmodel = \"gpt-6-luna\"\n".utf8))
        let keys = Self.load(Self.keychain(), Self.resolver(saved: saved, file: edited))
        #expect(
            keys.providers == [.openai]
                && keys.facts.routing == .fromFile(provider: "openai", customHost: false))
        // Deleted after the save: no file, no key.
        let gone = Self.load(Self.keychain(), Self.resolver(saved: saved, file: .missing))
        #expect(gone.providers.isEmpty && gone.facts.routing == .notSetUp)
        // An unsafe file never counts as the saved one either.
        let unsafe = Self.load(Self.keychain(), Self.resolver(saved: saved, file: .refused(.notOwned)))
        #expect(unsafe.providers.isEmpty)
    }

    @Test func aFileWithACustomHostSaysSoInTheMenu() {  // security L3
        let file = PeekResult.bytes(
            Array(
                "[planner]\nprovider = \"anthropic\"\nbase_url = \"https://proxy.example.com\"\nallow_custom_host = true\n"
                    .utf8))
        let keys = Self.load(Self.keychain(), Self.resolver(saved: nil, file: file))
        #expect(keys.facts.routing == .fromFile(provider: "anthropic", customHost: true))
        var snapshot = SessionHost.Snapshot(
            phase: .ready, mode: .rehearsal, agentName: nil, unexpectedLive: false)
        snapshot.routing = keys.facts.routing
        let menu = MenuModel(snapshot, build: "x")
        #expect(menu.items.contains { $0.title == AppText.modelFromFile("anthropic", customHost: true) })
        #expect(AppText.modelFromFile("anthropic", customHost: true).contains("custom host"))
    }

    @Test func resolutionRunsOnTheKeySourceQueue() {  // L-d (X3): never the caller's or the main queue
        let labels = LockedBox<[String]>()
        let note: @Sendable () -> Void = {
            let label = String(cString: __dispatch_queue_get_label(nil))
            labels.set((labels.value ?? []) + [label + (Thread.isMainThread ? " main" : "")])
        }
        let resolver = RoutedResolver(
            saved: {
                note()
                return nil
            },
            peek: {
                note()
                return .bytes(Array("[planner]\nprovider = \"openai\"\n".utf8))
            })
        _ = Self.load(Self.keychain(), resolver)
        #expect(labels.value == ["dev.handcuffs.keysource", "dev.handcuffs.keysource"])
    }

    @Test func theResolverNeverPersistsTheDerivedProvider() throws {  // mutant 37, G-S7
        let file = try AppSources.files(in: ["HCAppCore"]).first {
            $0.path == "HCAppCore/RoutedProviders.swift"
        }
        let code = try #require(file?.code)
        #expect(!code.contains(".save(") && !code.contains("SetupStore"))
    }

    @Test func aDeniedRoutedProviderIsReportedAsAnIssue() {
        let keychain = Self.keychain()
        keychain.failData("handcuffs-anthropic", KeychainCode.userCanceled)
        let keys = Self.load(
            keychain, Self.resolver(saved: SetupGoldens.choice("anthropic", "claude-opus-5-5")))
        #expect(keys.providers.isEmpty && keys.facts.issue == .denied)
    }

    // --- presence (item 6, 7) ------------------------------------------------------------------------------

    @Test func storedReadsNoDataAndAmbiguousIsNotStored() {
        let keychain = FakeKeychain()
        let store = KeyStore(backend: keychain, account: "tester")
        #expect(offMain { store.stored(.openai) } == .missing)
        keychain.put("handcuffs-openai", Canary.make())
        #expect(offMain { store.stored(.openai) } == .present)
        keychain.put("handcuffs-openai", account: "other", Canary.make())
        #expect(offMain { store.stored(.openai) } == .ambiguous)
        #expect(!keychain.log.contains { $0.hasPrefix("read ") })
    }

    // --- the host (R-B / item 8, R-C / D1) ------------------------------------------------------------------

    @Test func reloadInFailedUsesRetry() {  // item 8, mutant 29
        var timing = SessionHost.Timing()
        timing.crashLimit = 2
        let rig = Rig(timing: timing)
        rig.ready()
        rig.launcher.exit(rig.launcher.lastPid, code: 1)  // unexplained crash 1: backoff, then a respawn
        rig.scheduler.advance(30)
        rig.launcher.channel.state(.ready, seq: 1)
        rig.launcher.exit(rig.launcher.lastPid, code: 1)  // crash 2: the guard trips
        #expect(rig.phase == .failed(.wontStart))
        let spawned = rig.launcher.specs.count
        rig.host.reload()
        #expect(rig.launcher.specs.count == spawned + 1 && rig.phase == .starting)
        rig.launcher.channel.state(.ready, seq: 1)
        rig.launcher.exit(rig.launcher.lastPid, code: 1)  // retry cleared the guard: one crash isn't a loop
        #expect(rig.phase != .failed(.wontStart))
    }

    @Test func reloadWithATreeStopsItAndTheNextTreeGetsAFreshLoad() {
        let keys = CountingKeySource()
        let rig = Rig(keys: keys)
        rig.ready()
        rig.host.reload()
        #expect(rig.launcher.stop.writes == 1)
        rig.launcher.exit(rig.launcher.lastPid)
        #expect(keys.loads == 2 && rig.launcher.specs.count == 2)
    }

    @Test func aPendingLoadShowsTheWaitingLineAndStopStaysEnabled() {  // D1, inverted mutant 20
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        #expect(rig.snapshot.keysPending)
        let menu = MenuModel(rig.snapshot, build: "x")
        #expect(menu.items.contains { $0.title == AppText.waitingForKeychain })
        let stop = menu.items.first { $0.action == .stop }
        #expect(stop?.enabled == true)
        rig.host.stop()  // F107 L4: the pending load's keys are dropped, and a fresh load starts
        keys.complete(Canary.keys([.anthropic: Canary.make()]))
        #expect(rig.launcher.specs.isEmpty && keys.loads == 2)
        keys.complete(.empty)
        #expect(rig.launcher.specs.count == 1 && !rig.snapshot.keysPending)
        #expect(
            !MenuModel(rig.snapshot, build: "x").items.contains { $0.title == AppText.waitingForKeychain })
    }

    @Test func theLoadFactsReachTheSnapshot() {
        let facts = KeyFacts(routing: .fromFile(provider: "openai", customHost: false), issue: .denied)
        let rig = Rig(keys: FactsKeySource(facts: facts))
        rig.host.start()
        #expect(
            rig.snapshot.keyIssue == .denied
                && rig.snapshot.routing == .fromFile(provider: "openai", customHost: false))
        let menu = MenuModel(rig.snapshot, build: "x")
        #expect(menu.items.contains { $0.action == .tryKeychain && $0.enabled })
        #expect(menu.items.contains { $0.title == AppText.modelFromFile("openai", customHost: false) })
    }
}

final class LockedBox<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: T?
    func set(_ value: T) { lock.withLock { stored = value } }
    var value: T? { lock.withLock { stored } }
}

final class CountingKeySource: KeySource, @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    var delivery: KeyDelivery { .inline }
    var loads: Int { lock.withLock { count } }

    func load(_ done: @escaping @Sendable (KeySet) -> Void) {
        lock.withLock { count += 1 }
        done(.empty)
    }
}

struct FactsKeySource: KeySource {
    let facts: KeyFacts
    var delivery: KeyDelivery { .inline }
    func load(_ done: @escaping @Sendable (KeySet) -> Void) { done(KeySet([:], facts: facts)) }
}
