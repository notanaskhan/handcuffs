import Darwin
import Dispatch
import Foundation
import Testing

@testable import HCAppCore

/// F107 test step 4, K3/K5 and Rev 2 R5 (docs/sprints/F107.md): keys at each spawn, on fakes. No real keychain,
/// no real process, no real time.
@Suite struct KeySpawnTests {
    static func stopAndRespawn(_ rig: Rig) {
        rig.host.stop()
        rig.launcher.exit(rig.launcher.lastPid)  // the group is gone: the host respawns
    }

    // --- step 4: delete, rotate ----------------------------------------------------------------------------

    @Test func deletingAKeyRemovesItFromTheNextSpawnAndRotationUsesTheNewValue() {
        let keychain = FakeKeychain()
        let first = Canary.make()
        keychain.put("handcuffs-anthropic", account: "testuser", first)
        let store = KeyStore(backend: keychain, account: "tester")
        let rig = Rig(keys: StoreKeySource(store: store))
        rig.ready()
        #expect(spawnedEnv(rig.launcher.specs[0])["HC_ANTHROPIC_KEY"] == first)

        #expect(offMain { store.delete(.anthropic) } == .missing)
        #expect(keychain.log.contains("delete handcuffs-anthropic") && keychain.all.isEmpty)
        Self.stopAndRespawn(rig)
        #expect(rig.launcher.specs.count == 2)
        #expect(!spawnedEnv(rig.launcher.specs[1]).keys.contains { $0.hasSuffix("_KEY") })

        let second = Canary.make()
        #expect(offMain { store.set(.anthropic, value: second) } == .present)
        rig.launcher.channel.state(.ready, seq: 1)
        Self.stopAndRespawn(rig)
        #expect(rig.launcher.specs.count == 3)
        #expect(spawnedEnv(rig.launcher.specs[2])["HC_ANTHROPIC_KEY"] == second)
        #expect(spawnedEnv(rig.launcher.specs[0])["HC_ANTHROPIC_KEY"] == first)  // env is fixed per spawn
    }

    @Test func theHostKeepsNoKeyAfterTheSpawn() {  // K4, mutant 30
        let rig = Rig(keys: StoreKeySource(store: Self.storeWith(.anthropic, Canary.make())))
        rig.ready()
        #expect(rig.launcher.specs[0].env.keys != .empty)
        #expect(rig.host.tree?.spec.env.keys == .empty)
        #expect(rig.host.tree?.spec.env.values == rig.launcher.specs[0].env.values)
    }

    // --- R5: the host while a load is pending ---------------------------------------------------------------

    @Test func startingIsPublishedAtLoadStartAndNothingTimesOutWhilePending() {  // mutant 28
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        #expect(rig.phase == .starting && rig.snapshots.count == 1)
        #expect(keys.loads == 1 && rig.launcher.specs.isEmpty)
        rig.scheduler.advance(60)  // far past readyTimeout (10 s)
        #expect(rig.phase == .starting && rig.launcher.specs.isEmpty && rig.launcher.stops.isEmpty)
        keys.complete(.empty)
        #expect(rig.launcher.specs.count == 1)
        rig.scheduler.advance(9.9)
        #expect(rig.launcher.stop.writes == 0)  // the ready timeout counts from the spawn
        rig.scheduler.advance(0.2)
        #expect(rig.launcher.stop.writes == 1)
    }

    @Test func retryAndStartWhilePendingStartNoSecondLoad() {  // mutant 27
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        rig.host.retry()
        rig.host.retry()
        rig.host.start()
        #expect(keys.loads == 1)
        keys.complete(.empty)
        keys.complete(.empty)  // nothing else pending: a no-op
        #expect(rig.launcher.specs.count == 1)
    }

    @Test func aDuplicateCompletionSpawnsOnce() {
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        keys.replay(0, .empty)
        keys.replay(0, .empty)
        #expect(rig.launcher.specs.count == 1 && rig.host.spawned == 1)
    }

    @Test func aRespawnAfterStopLoadsAfreshAndNeverReusesTheOldSet() {  // mutant 24
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        let old = Canary.make()
        let new = Canary.make()
        rig.host.start()
        keys.complete(Canary.keys([.gemini: old]))
        rig.launcher.channel.state(.ready, seq: 1)
        Self.stopAndRespawn(rig)
        #expect(keys.loads == 2 && rig.launcher.specs.count == 1)
        keys.complete(Canary.keys([.gemini: new]))
        #expect(spawnedEnv(rig.launcher.specs[1])["HC_GEMINI_KEY"] == new)
    }

    @Test func aCompletionAfterQuitSpawnsNothing() {  // mutant 26
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        rig.quit()
        #expect(rig.replies == 1)  // Quit didn't wait for the load
        keys.complete(Canary.keys([.anthropic: Canary.make()]))
        #expect(rig.launcher.specs.isEmpty && rig.host.spawned == 0)
        #expect(rig.phase == .quitting)
    }

    @Test func aStaleGenerationIsIgnored() {  // mutant 26
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        keys.complete(.empty)
        rig.launcher.channel.state(.ready, seq: 1)
        Self.stopAndRespawn(rig)  // generation 2 pending
        keys.replay(0, Canary.keys([.openai: Canary.make()]))  // generation 1's callback again
        #expect(rig.launcher.specs.count == 1)
        keys.complete(.empty)
        #expect(rig.launcher.specs.count == 2)
        #expect(!spawnedEnv(rig.launcher.specs[1]).keys.contains("HC_OPENAI_KEY"))
    }

    @Test func aCompletionAfterFailedIsIgnored() {
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.launcher.fail = true  // every spawn fails: counted, reloaded, then failed at the crash limit
        rig.host.start()
        keys.complete(.empty)
        keys.complete(.empty)
        keys.complete(.empty)
        #expect(rig.phase == .failed(.wontStart) && keys.loads == 3)
        keys.replay(2, Canary.keys([.anthropic: Canary.make()]))  // a late callback after failed
        #expect(rig.phase == .failed(.wontStart) && rig.host.spawned == 0)
        rig.launcher.fail = false
        rig.host.retry()  // after failed, retry starts exactly one load
        #expect(keys.loads == 4 && rig.phase == .starting)
        keys.complete(.empty)
        #expect(rig.launcher.specs.count == 1)
    }

    @Test func noBrainMeansNoLoadAndNoPrompt() {
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.located = .failure(.missing)
        rig.host.start()
        #expect(keys.loads == 0 && rig.phase == .failed(.noBrain))
    }

    /// L4 (security review): a Stop while a key load is pending means that load's keys are never spawned with;
    /// like any Stop, a fresh tree follows, from a fresh load.
    @Test func stopWhilePendingSpawnsNothingFromThatLoad() {
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        let before = Canary.make()
        let after = Canary.make()
        rig.host.start()
        rig.host.stop()
        #expect(rig.log.all.isEmpty && rig.phase == .starting)  // no tree: no stop byte to write
        keys.complete(Canary.keys([.anthropic: before]))
        #expect(rig.launcher.specs.isEmpty && rig.host.spawned == 0)
        #expect(keys.loads == 2)  // a fresh load for the next tree
        keys.complete(Canary.keys([.anthropic: after]))
        #expect(rig.launcher.specs.count == 1)
        #expect(spawnedEnv(rig.launcher.specs[0])["HC_ANTHROPIC_KEY"] == after)
    }

    @Test func aStopForAnOlderLoadDoesNotCancelTheNextOne() {
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        rig.host.stop()
        rig.host.stop()  // repeated Stops while pending still drop only that load
        keys.complete(.empty)
        keys.complete(.empty)
        #expect(rig.launcher.specs.count == 1 && keys.loads == 2)
    }

    @Test func aStopWhilePendingThenQuitSpawnsNothing() {
        let keys = ManualKeySource()
        let rig = Rig(keys: keys)
        rig.host.start()
        rig.host.stop()
        rig.quit()
        keys.complete(.empty)
        #expect(rig.launcher.specs.isEmpty && keys.loads == 1 && rig.replies == 1)
    }

    @Test func aCompletionOnAForeignQueueHopsToTheHostQueue() {
        let source = ForeignQueueKeySource(keys: Canary.keys([.anthropic: Canary.make()]))
        let rig = Rig(keys: source)
        rig.host.start()
        source.queue.sync {}
        rig.host.queue.sync {}
        #expect(rig.host.spawned == 1)
        #expect(rig.launcher.specs.count == 1)
        #expect(spawnedEnv(rig.launcher.specs[0])["HC_ANTHROPIC_KEY"] == source.keys.env["HC_ANTHROPIC_KEY"])
    }

    // --- K5: the real source never loads on the caller's queue ---------------------------------------------

    @Test func theKeychainSourceLoadsOffTheCallersQueue() {
        let keychain = FakeKeychain()
        keychain.put("handcuffs-anthropic", Canary.make())
        let gate = DispatchSemaphore(value: 0)
        let entered = DispatchSemaphore(value: 0)
        keychain.during = {
            entered.signal()
            gate.wait()
        }
        // F154: the source reads only the routed provider (here the saved anthropic choice).
        // F154 L2: the saved choice counts only while routing.toml is still its rendering.
        let choice = SetupGoldens.choice("anthropic", "claude-opus-5-5")
        let rendered = RoutingRender.render(choice) ?? []
        let routed = RoutedResolver(saved: { choice }, peek: { .bytes(rendered) })
        let source = KeychainKeySource(store: KeyStore(backend: keychain, account: "tester"), routed: routed)
        let got = DispatchSemaphore(value: 0)
        let returned = DispatchSemaphore(value: 0)
        let free = DispatchSemaphore(value: 0)
        let caller = DispatchQueue(label: "test.caller")
        // Every wait has a timeout, so a load that turned synchronous fails here instead of hanging (LOW 2).
        caller.async {
            source.load { _ in got.signal() }
            returned.signal()  // load returned although the keychain call is still blocked
        }
        #expect(entered.wait(timeout: .now() + 5) == .success)
        #expect(returned.wait(timeout: .now() + 2) == .success)
        caller.async { free.signal() }  // the caller's queue is free while the keychain call blocks
        #expect(free.wait(timeout: .now() + 2) == .success)
        for _ in 0..<KeyProvider.allCases.count * 2 { gate.signal() }  // always release the fake
        #expect(got.wait(timeout: .now() + 5) == .success)
        #expect(source.delivery == .anyQueue)
    }

    static func storeWith(_ provider: KeyProvider, _ value: String) -> KeyStore {
        let keychain = FakeKeychain()
        keychain.put(provider.service, value)
        return KeyStore(backend: keychain, account: "tester")
    }
}

extension KeySet {
    /// The env names and values (tests only).
    var env: [String: String] {
        spawnedEnv(
            SessionSpec(brain: BrainLocation(path: "/x"), env: BrainEnvironment(from: [:], keys: self))
        )
        .filter { $0.key.hasSuffix("_KEY") }
    }
}
