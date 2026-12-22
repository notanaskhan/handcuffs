import Dispatch

/// F154 (docs/sprints/F154.md § 0.6, § 0.10): what the model setup panel holds and does. Confined to the
/// worker's delivery queue (main in the app); every keychain call and file write runs on the worker's own
/// queue, never main (S9). Strings live in `ModelSetupViewModel` / `AppText`, never here (G-K3).
///
/// - Presence comes from `KeyStore.stored` (attributes only, no prompt); "checking" until it answers, which may
///   wait behind a read already on the store's queue (item 6). Ambiguous isn't a stored key (item 7).
/// - Save: the key (if typed) into the Keychain, then routing.toml; the choice is stored right after the rename
///   (item 9); then the host reloads (a fresh tree, still Rehearsal). A failed key save keeps the field.
/// - Save is refused while a task runs: it never ends one by surprise (ADR 0063: an idle Live session may).
/// - "Try again" resets the keychain denial memo, then reloads the host (retry in `.failed`, item 8).
public protocol SetupHostControl: AnyObject {
    var setupSnapshot: SessionHost.Snapshot { get }
    func reload()
}

extension SessionHost: SetupHostControl {
    public var setupSnapshot: Snapshot { snapshot }
}

/// Runs work off the delivery queue and hands the result back on it.
public struct SetupWorker: Sendable {
    let work: DispatchQueue
    let deliver: DispatchQueue

    public init(work: DispatchQueue, deliver: DispatchQueue) {
        self.work = work
        self.deliver = deliver
    }

    func run<R: Sendable>(_ body: @escaping @Sendable () -> R, then: @escaping @Sendable (R) -> Void) {
        let deliver = deliver
        work.async {
            dispatchPrecondition(condition: .notOnQueue(.main))
            let result = body()
            deliver.async { then(result) }
        }
    }
}

public final class ModelSetupModel: @unchecked Sendable {
    public enum Presence: Sendable, Equatable {
        case notNeeded, checking, present, missing, ambiguous, error
    }

    public enum Notice: Sendable, Equatable {
        case saved, savedUnsynced, savedRestartLater, keySavedFileUnchanged, keyNotSaved, keyDeleted
        case write(WriteRefusal)
    }

    public enum Block: Sendable, Equatable {
        case busy, working, checking, notAKey, needKey
        case refusal(SetupRefusal)
    }

    enum SaveResult: Sendable {
        case keyFailed
        case wrote(WriteOutcome, keySaved: Bool)
    }

    let keyStore: KeyStore
    let writer: RoutingWriter
    let store: SetupStore
    let host: SetupHostControl
    let worker: SetupWorker

    public private(set) var providerID = ModelCatalog.providers[0].id
    public private(set) var model = ModelCatalog.providers[0].models[0]
    public private(set) var address = ""
    public private(set) var key = SecretText.empty
    public private(set) var presence = Presence.checking
    public private(set) var busy = false
    public private(set) var confirming = false
    public private(set) var notice: Notice?
    public var onChange: (() -> Void)?
    private var presenceToken = 0
    /// L1: a save finished while a task ran; the host reloads when it is idle.
    private var reloadPending = false
    /// L4: the key went into the Keychain, and the routing file is waiting for the replace confirmation.
    private var keyStoredAwaitingConfirm = false

    public init(
        keyStore: KeyStore, writer: RoutingWriter, store: SetupStore, host: SetupHostControl,
        worker: SetupWorker
    ) {
        self.keyStore = keyStore
        self.writer = writer
        self.store = store
        self.host = host
        self.worker = worker
    }

    public var provider: CatalogProvider { ModelCatalog.provider(providerID) ?? ModelCatalog.providers[0] }
    public var choice: Result<ModelChoice, SetupRefusal> {
        ModelChoice.make(provider: providerID, model: model, address: address)
    }
    public var snapshot: SessionHost.Snapshot { host.setupSnapshot }

    /// Fills the fields from the saved choice (or the first catalog entry) and checks the key's presence.
    public func open() {
        notice = nil
        confirming = false
        key = .empty
        if let saved = store.saved() {
            providerID = saved.provider.id
            model = saved.model
            address = saved.address?.url ?? ""
        }
        checkPresence()
    }

    public func choose(provider id: String) {
        guard let picked = ModelCatalog.provider(id), picked.id != providerID else { return }
        providerID = picked.id
        model = picked.models.first ?? ""
        address = ""
        key = .empty
        notice = nil
        confirming = false
        checkPresence()
    }

    public func setModel(_ text: String) { update { model = text } }
    public func setAddress(_ text: String) { update { address = text } }
    public func setKey(_ secret: SecretText) { update { key = secret } }
    /// The host's snapshot changed. A reload postponed by a running task (security L1) runs once it's idle.
    /// `refresh` is called from inside the host's own snapshot callback, so the reload is dispatched (L-f): the
    /// host never re-enters itself.
    public func refresh() {
        if reloadPending && !taskActive {
            reloadPending = false
            worker.deliver.async { [weak self] in
                guard let self, !taskActive else {
                    self?.reloadPending = true  // a task began in between: wait for the next idle
                    return
                }
                host.reload()
            }
        }
        changed()
    }

    /// A task runs: nothing here may stop it. ADR 0063: an idle Live session may reload (it respawns Live).
    var taskActive: Bool {
        if case .working = snapshot.phase { return true }
        return false
    }

    /// Why Save is off, or nil when it may run.
    public var block: Block? {
        if busy { return .busy }
        if taskActive { return .working }
        if case .failure(let refusal) = choice { return .refusal(refusal) }
        guard provider.access == .apiKey else { return nil }
        if !key.isEmpty { return key.looksLikeKey ? nil : .notAKey }
        if presence == .checking { return .checking }
        return presence == .present ? nil : .needKey
    }

    public func save(confirmed: Bool = false) {
        guard block == nil, case .success(let choice) = choice else { return }
        busy = true
        notice = nil
        confirming = false
        let secret = key
        let lastSaved = store.saved().flatMap(RoutingRender.render)
        let (keyStore, writer, store) = (keyStore, writer, store)
        worker.run(
            {
                var keySaved = false
                if let provider = choice.provider.keyProvider, !secret.isEmpty {
                    guard secret.save(into: keyStore, for: provider) == .present else { return .keyFailed }
                    keySaved = true
                }
                guard let bytes = RoutingRender.render(choice) else {
                    return .wrote(.refused(.failed), keySaved: keySaved)
                }
                let outcome = writer.write(bytes, lastSaved: lastSaved, confirmed: confirmed) {
                    store.save(choice)
                }
                return SaveResult.wrote(outcome, keySaved: keySaved)
            },
            then: { [weak self] result in self?.finish(result) })
        changed()
    }

    public func confirmReplace() { save(confirmed: true) }

    /// Security L4: the key may already be in the Keychain when the replace is cancelled; say so.
    public func cancelReplace() {
        update {
            confirming = false
            if keyStoredAwaitingConfirm { notice = .keySavedFileUnchanged }
            keyStoredAwaitingConfirm = false
        }
    }

    public func deleteKey() {
        guard let provider = provider.keyProvider, !busy else { return }
        busy = true
        let keyStore = keyStore
        worker.run(
            { keyStore.delete(provider) },
            then: { [weak self] _ in
                guard let self else { return }
                busy = false
                notice = .keyDeleted
                checkPresence()
            })
        changed()
    }

    /// R-B: forget the remembered denials, then reload so the next tree reads the keychain again.
    public func tryAgain() {
        let keyStore = keyStore
        worker.run(
            { keyStore.resetDenials() },
            then: { [weak self] _ in
                guard let self else { return }
                host.reload()
                checkPresence()
            })
    }

    private func finish(_ result: SaveResult) {
        busy = false
        switch result {
        case .keyFailed:
            notice = .keyNotSaved  // the value stays in the field (ADR 0042 residual risk 3)
        case .wrote(let outcome, let keySaved):
            if keySaved { key = .empty }
            keyStoredAwaitingConfirm = false
            switch outcome {
            case .written, .writtenUnsynced:
                notice = outcome == .written ? .saved : .savedUnsynced
                // Security L1: a task may have started (or Live begun) while the save waited, e.g. on a
                // keychain prompt. Never stop it for a setting: reload once the host is idle again.
                if taskActive {
                    reloadPending = true
                    notice = .savedRestartLater
                } else {
                    host.reload()
                }
            case .needsConfirm:
                confirming = true
                keyStoredAwaitingConfirm = keySaved
            case .refused(let refusal): notice = .write(refusal)
            }
            if keySaved { return checkPresence() }
        }
        changed()
    }

    private func checkPresence() {
        presenceToken += 1
        guard let provider = provider.keyProvider else {
            presence = .notNeeded
            return changed()
        }
        presence = .checking
        let token = presenceToken
        let keyStore = keyStore
        worker.run(
            { keyStore.stored(provider) },
            then: { [weak self] found in
                guard let self, token == presenceToken else { return }
                switch found {
                case .present: presence = .present
                case .missing: presence = .missing
                case .ambiguous: presence = .ambiguous
                case .error: presence = .error
                }
                changed()
            })
        changed()
    }

    private func update(_ body: () -> Void) {
        body()
        changed()
    }

    private func changed() { onChange?() }
}
