import Darwin
import Dispatch
import Foundation
import Testing

@testable import HCAppCore

/// F154 the setup model (docs/sprints/F154.md § 0.6, § 0.8, § 0.10, § 6.1 steps 2, 4, 5, § 6.2): presence
/// without key reads ("Checking…" behind a pending read), key save off-main and kept on failure, save ordering
/// (item 9), save refused during a task or Live, the respawn stays Rehearsal, and a canary key reaches nothing
/// but the keychain fake and the spawned spec.
@Suite struct ModelSetupModelTests {
    final class Harness: @unchecked Sendable {
        let keychain = FakeKeychain()
        let settings = LockedSettings()
        let temp: TempBase
        let rig = Rig()
        let ui = DispatchQueue(label: "test.setup.ui")
        let work = DispatchQueue(label: "test.setup.work")
        let store: KeyStore
        let writer: RoutingWriter
        var model: ModelSetupModel!

        init() throws {
            temp = try TempBase()
            store = KeyStore(backend: keychain, account: "tester")
            writer = RoutingWriter(location: temp.location)
            let setupStore = SetupStore(settings: settings)
            model = ModelSetupModel(
                keyStore: store, writer: writer, store: setupStore, host: rig.host,
                worker: SetupWorker(work: work, deliver: ui))
        }

        /// Runs `body` on the model's queue, then waits until the worker and the model's queue are idle.
        func act(_ body: @escaping @Sendable (ModelSetupModel) -> Void) {
            let model = model!
            ui.sync { body(model) }
            settle()
        }

        func settle() {
            for _ in 0..<4 {
                work.sync {}
                ui.sync {}
            }
        }

        func read<T>(_ body: (ModelSetupModel) -> T) -> T { ui.sync { body(model) } }
        var view: ModelSetupViewModel { read { ModelSetupViewModel($0) } }
    }

    @Test func openingChecksPresenceWithoutReadingKeyData() throws {
        let h = try Harness()
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.act { $0.open() }
        #expect(h.read(\.presence) == .present)
        #expect(!h.keychain.log.contains { $0.hasPrefix("read ") })  // mutant 18
        h.act { $0.choose(provider: "openai") }
        #expect(h.read(\.presence) == .missing)
        h.act { $0.choose(provider: "ollama") }
        #expect(h.read(\.presence) == .notNeeded && !h.view.keyFieldVisible)
        #expect(h.keychain.mainThreadCalls == 0)
    }

    @Test func presenceWaitsBehindAPendingReadAndShowsChecking() throws {  // item 6, mutant 32
        let h = try Harness()
        h.keychain.put("handcuffs-anthropic", Canary.make())
        let gate = DispatchSemaphore(value: 0)
        let entered = DispatchSemaphore(value: 0)
        let once = LockedBox<Bool>()
        h.keychain.during = {
            if Thread.current.name == "test.blocking.read" && once.value == nil {
                once.set(true)
                entered.signal()
                gate.wait()
            }
        }
        let store = h.store
        let reader = Thread { _ = store.loadAll(only: [.anthropic]) }
        reader.name = "test.blocking.read"
        reader.start()
        #expect(entered.wait(timeout: .now() + 5) == .success)
        h.ui.sync { h.model.open() }
        #expect(h.read(\.presence) == .checking)
        #expect(h.view.keyLine == AppText.keyChecking && !h.view.saveEnabled)
        gate.signal()
        for _ in 0..<200 where h.read(\.presence) == .checking { usleep(5000) }
        h.settle()
        #expect(h.read(\.presence) == .present)
    }

    @Test func ambiguousPresenceNeedsAPastedKey() throws {  // item 7, mutant 28
        let h = try Harness()
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.keychain.put("handcuffs-anthropic", account: "other", Canary.make())
        h.act { $0.open() }
        #expect(h.read(\.presence) == .ambiguous && !h.view.saveEnabled)
        #expect(h.view.keyLine == AppText.keyAmbiguous)
        h.act { $0.setKey(SecretText(Canary.make())) }
        #expect(h.view.saveEnabled)
        h.act { $0.save() }
        #expect(h.keychain.all.filter { $0.service == "handcuffs-anthropic" }.count == 1)
    }

    @Test func aFailedKeySaveKeepsTheFieldAndWritesNothing() throws {  // mutant 17
        let h = try Harness()
        let failing = FailingAddKeychain()
        let store = KeyStore(backend: failing, account: "tester")
        let model = ModelSetupModel(
            keyStore: store, writer: h.writer, store: SetupStore(settings: h.settings), host: h.rig.host,
            worker: SetupWorker(work: h.work, deliver: h.ui))
        h.model = model
        h.act { $0.open() }
        h.act { $0.setKey(SecretText(Canary.make())) }
        h.act { $0.save() }
        #expect(h.read { !$0.key.isEmpty })
        #expect(h.view.notice == AppText.keyNotSaved)
        #expect(!FileManager.default.fileExists(atPath: h.temp.file) && h.settings.snapshot.isEmpty)
    }

    @Test func saveOrderStoresTheChoiceRightAfterTheRename() throws {  // item 9, mutant 30
        let h = try Harness()
        let log = Log()
        h.settings.log = log
        h.writer.syncFolder = { _ in
            log.add("sync")
            return false
        }
        h.rig.ready()
        h.act { $0.open() }
        h.act { $0.setKey(SecretText(Canary.make())) }
        h.act { $0.save() }
        #expect(log.all == ["store setup.v1", "sync"])
        #expect(h.view.notice == AppText.savedUnsynced)
        #expect(h.rig.launcher.stop.writes == 1)  // then the tree is reloaded
        #expect(h.read { $0.key.isEmpty })
    }

    @Test func aFailureBeforeTheRenameStoresNothing() throws {
        let h = try Harness()
        h.writer.writeAll = { _, _ in false }
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.act { $0.open() }
        h.act { $0.save() }
        #expect(h.settings.snapshot.isEmpty && h.view.notice == AppText.fileNotWritten)
    }

    @Test func aForeignFileAsksBeforeReplacing() throws {
        let h = try Harness()
        try h.temp.makeFolder()
        try h.temp.writeFile("# mine\n")
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.act { $0.open() }
        h.act { $0.save() }
        #expect(h.view.confirmVisible && h.temp.fileText == "# mine\n" && h.settings.snapshot.isEmpty)
        h.act { $0.cancelReplace() }  // no key was stored by this save: no "Key saved" notice (47b)
        #expect(!h.view.confirmVisible && h.view.notice == nil)
        h.act { $0.save() }
        h.act { $0.confirmReplace() }
        #expect(!h.view.confirmVisible && h.temp.fileText.contains("[planner]"))
    }

    @Test func cancellingTheReplaceAfterTheKeyWasStoredSaysSo() throws {  // security L4, mutant 47
        let h = try Harness()
        try h.temp.makeFolder()
        try h.temp.writeFile("# mine\n")
        h.act { $0.open() }
        h.act { $0.setKey(SecretText(Canary.make())) }
        h.act { $0.save() }
        #expect(h.view.confirmVisible && h.keychain.all.count == 1)
        h.act { $0.cancelReplace() }
        #expect(!h.view.confirmVisible && h.view.notice == AppText.keySavedFileUnchanged)
        #expect(h.temp.fileText == "# mine\n" && h.settings.snapshot.isEmpty)
    }

    @Test func aTaskThatStartsDuringASavePostponesTheReload() throws {  // security L1, mutant 48
        let h = try Harness()
        h.rig.ready()
        h.act { $0.open() }
        h.act { $0.setKey(SecretText(Canary.make())) }
        let gate = DispatchSemaphore(value: 0)
        let entered = DispatchSemaphore(value: 0)
        let once = LockedBox<Bool>()
        h.keychain.during = {
            if once.value == nil {
                once.set(true)
                entered.signal()
                gate.wait()  // the keychain prompt is up
            }
        }
        h.ui.sync { h.model.save() }
        #expect(entered.wait(timeout: .now() + 5) == .success)
        h.rig.launcher.channel.state(.working, seq: 2, app: "Notes")  // a task starts meanwhile
        gate.signal()
        h.settle()
        #expect(h.rig.launcher.stop.writes == 0)  // the running task is not stopped by the save
        #expect(h.view.notice == AppText.savedRestartLater && h.settings.snapshot.count == 1)
        h.act { $0.refresh() }
        #expect(h.rig.launcher.stop.writes == 0)  // still working: still postponed
        h.rig.launcher.channel.state(.ready, seq: 3)
        h.act { $0.refresh() }
        #expect(h.rig.launcher.stop.writes == 1)  // idle again: the postponed reload runs, once
        h.act { $0.refresh() }
        #expect(h.rig.launcher.stop.writes == 1)
    }

    @Test func saveIsRefusedWhileATaskRunsOrLive() throws {  // step 5, mutant 21
        let h = try Harness()
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.rig.ready()
        h.act { $0.open() }
        #expect(h.view.saveEnabled)
        h.rig.launcher.channel.state(.working, seq: 2, app: "Notes")
        h.act { $0.refresh() }
        #expect(!h.view.saveEnabled && h.view.reason == AppText.saveWhileWorking)
        h.act { $0.save() }
        #expect(!FileManager.default.fileExists(atPath: h.temp.file))
    }

    @Test func saveIsRefusedInLive() throws {  // step 5, mutant 21b
        let h = try Harness()
        let host = FakeSetupHost()
        h.model = ModelSetupModel(
            keyStore: h.store, writer: h.writer, store: SetupStore(settings: h.settings), host: host,
            worker: SetupWorker(work: h.work, deliver: h.ui))
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.act { $0.open() }
        #expect(h.view.saveEnabled)
        host.setupSnapshot.mode = .live
        h.act { $0.refresh() }
        #expect(!h.view.saveEnabled && h.view.reason == AppText.saveWhileWorking)
        h.act { $0.save() }
        #expect(!FileManager.default.fileExists(atPath: h.temp.file) && host.reloads == 0)
    }

    @Test func liveBeginningDuringASavePostponesTheReload() throws {  // security L1, mutant 48d; L-f
        let h = try Harness()
        let host = FakeSetupHost()
        h.model = ModelSetupModel(
            keyStore: h.store, writer: h.writer, store: SetupStore(settings: h.settings), host: host,
            worker: SetupWorker(work: h.work, deliver: h.ui))
        h.act { $0.open() }
        h.act { $0.setKey(SecretText(Canary.make())) }
        let gate = DispatchSemaphore(value: 0)
        let entered = DispatchSemaphore(value: 0)
        let once = LockedBox<Bool>()
        h.keychain.during = {
            if once.value == nil {
                once.set(true)
                entered.signal()
                gate.wait()
            }
        }
        h.ui.sync { h.model.save() }
        #expect(entered.wait(timeout: .now() + 5) == .success)
        host.setupSnapshot.mode = .live
        gate.signal()
        h.settle()
        #expect(host.reloads == 0 && h.view.notice == AppText.savedRestartLater)
        host.setupSnapshot.mode = .rehearsal
        // L-f: refresh() is called from the host's own onChange; the reload must not run inside it.
        h.ui.sync { h.model.refresh() }
        #expect(host.reloads == 0)
        h.settle()
        #expect(host.reloads == 1)
        h.act { $0.refresh() }
        #expect(host.reloads == 1)
    }

    @Test func deleteKeyRemovesTheItemAndSaysSo() throws {  // L-g
        let h = try Harness()
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.act { $0.open() }
        #expect(h.read(\.presence) == .present && h.view.deleteEnabled)
        h.act { $0.deleteKey() }
        #expect(h.keychain.all.isEmpty && h.read(\.presence) == .missing)
        #expect(h.view.notice == AppText.keyDeleted && !h.view.deleteEnabled && !h.view.saveEnabled)
        #expect(h.keychain.mainThreadCalls == 0)
    }

    @Test func afterSaveTheRespawnedTreeIsRehearsal() throws {  // step 5, S8
        let h = try Harness()
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.rig.ready()
        h.act { $0.open() }
        h.act { $0.save() }
        h.rig.launcher.exit(h.rig.launcher.lastPid)
        #expect(h.rig.launcher.specs.count == 2)
        #expect(h.rig.launcher.specs[1].arguments == [h.rig.launcher.specs[1].brain.path, "session"])
        #expect(h.rig.mode == .rehearsal)
        #expect(Array(h.settings.snapshot.keys) == [SetupStore.key])
    }

    @Test func tryAgainResetsDenialsAndReloads() throws {  // R-B, mutant 19
        let h = try Harness()
        h.keychain.put("handcuffs-anthropic", Canary.make())
        h.keychain.failData("handcuffs-anthropic", KeychainCode.userCanceled)
        #expect(offMain { h.store.read(.anthropic).1 } == .denied)
        #expect(offMain { h.store.read(.anthropic).1 } == .denied)  // memoised: no second prompt
        h.rig.ready()
        h.act { $0.tryAgain() }
        #expect(offMain { h.store.read(.anthropic).1 } == .present)
        #expect(h.rig.launcher.stop.writes == 1)
    }

    @Test func aCanaryKeyReachesOnlyTheKeychainAndTheSpawnedSpec() throws {  // step 2, S1
        let h = try Harness()
        let canary = Canary.make()
        let keys = KeychainKeySource(
            store: h.store,
            routed: RoutedResolver(
                saved: { [settings = h.settings] in SetupStore(settings: settings).saved() },
                peek: { [location = h.temp.location] in RoutingPeek.peek(location, files: RealSetupFiles()) })
        )
        let rig = Rig(keys: keys)
        let model = ModelSetupModel(
            keyStore: h.store, writer: h.writer, store: SetupStore(settings: h.settings), host: rig.host,
            worker: SetupWorker(work: h.work, deliver: h.ui))
        h.model = model
        h.act { $0.open() }
        h.act { $0.setKey(SecretText(canary)) }
        let described = h.read { model -> String in
            var dumped = String(describing: model) + String(reflecting: model) + String(describing: model.key)
            dump(model, to: &dumped)  // mutant 16b: the model's and the secret's reflection hold no key
            dump(model.key, to: &dumped)
            return dumped
        }
        h.act { $0.save() }
        rig.host.start()
        for _ in 0..<200 where rig.launcher.specs.isEmpty { usleep(5000) }
        #expect(rig.launcher.specs.count == 1)
        #expect(spawnedEnv(rig.launcher.specs[0])["HC_ANTHROPIC_KEY"] == canary)
        #expect(h.keychain.all.contains { String(decoding: $0.data, as: UTF8.self) == canary })
        var texts = [described, h.temp.fileText, h.settings.snapshot.description]
        texts += h.temp.names.map { name in
            String(
                decoding: (try? Data(contentsOf: URL(fileURLWithPath: h.temp.folder + "/" + name))) ?? Data(),
                as: UTF8.self)
        }
        texts += rig.launcher.specs.flatMap { $0.arguments + $0.env.strings }
        texts.append(String(describing: rig.snapshot))
        let view = h.view
        var dumped = ""
        dump(view, to: &dumped)
        texts += view.allText + [dumped, h.read { String(reflecting: $0.key) }]
        for text in texts { #expect(!text.contains(canary)) }
    }

    @Test func noNumberIsShownAnywhere() throws {  // step 4, mutant 15
        let h = try Harness()
        var texts: [String] = []
        for provider in ModelCatalog.providers {
            h.act { $0.choose(provider: provider.id) }
            for model in provider.models {
                h.act { $0.setModel(model) }
                texts += h.view.allText.map { $0.replacingOccurrences(of: model, with: "") }
            }
        }
        texts += AppText.setupLines
        let pattern = /\d+(\.\d+)?\s*(ms|s|sec|%|tok|tokens|\$|x)\b/
        for text in texts {
            #expect(text.firstMatch(of: pattern) == nil, "\(text)")
            let stripped = ModelCatalog.providers.flatMap(\.models).reduce(text) {
                $0.replacingOccurrences(of: $1, with: "")
            }
            #expect(!stripped.contains { $0.isNumber }, "\(text)")
        }
        #expect(h.view.metricsLine == AppText.notMeasured)
    }
}

/// A host whose snapshot the test sets (Live can't be reached through the F101 host: it stops an unasked Live).
final class FakeSetupHost: SetupHostControl, @unchecked Sendable {
    private let lock = NSLock()
    private var snapshot = SessionHost.Snapshot(
        phase: .ready, mode: .rehearsal, agentName: nil, unexpectedLive: false)
    private var count = 0

    var setupSnapshot: SessionHost.Snapshot {
        get { lock.withLock { snapshot } }
        set { lock.withLock { snapshot = newValue } }
    }

    var reloads: Int { lock.withLock { count } }

    func reload() { lock.withLock { count += 1 } }
}

final class LockedSettings: SettingsStore, @unchecked Sendable {
    private let lock = NSLock()
    private var values: [String: String] = [:]
    var log: Log?

    func string(forKey key: String) -> String? { lock.withLock { values[key] } }

    func set(_ value: String, forKey key: String) {
        lock.withLock { values[key] = value }
        log?.add("store \(key)")
    }

    var snapshot: [String: String] { lock.withLock { values } }
}

/// A keychain whose add always fails after the delete (ADR 0042 residual risk 3).
final class FailingAddKeychain: KeychainBackend, @unchecked Sendable {
    func accounts(service: String) -> Result<[String], KeychainFailure> {
        .failure(KeychainFailure(status: KeychainCode.itemNotFound))
    }
    func data(service: String, account: String) -> Result<[UInt8], KeychainFailure> {
        .failure(KeychainFailure(status: KeychainCode.itemNotFound))
    }
    func add(service: String, account: String, data: [UInt8]) -> Int32 { -25291 }
    func delete(service: String) -> Int32 { KeychainCode.itemNotFound }
}
