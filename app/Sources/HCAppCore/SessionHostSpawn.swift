import Darwin
import Dispatch
import Foundation

/// F101 spawning, with F107's key load in front of it (docs/sprints/F107.md § 0.4, Rev 2 R5; ADR 0042).
///
/// `start()` locates the brain first (no brain → no keychain prompt), then publishes `.starting` and asks the key
/// source for this spawn's keys. The completion is used only on the host's queue, only for the current
/// generation, and only if the host isn't quitting or failed and has no tree; anything else is dropped. While
/// a load is pending there is no tree: Quit replies at once, `start()`/`retry()` start no second load, and
/// nothing times out (the ready timeout is armed only after the spawn). A Stop then (security review L4) marks
/// the load: its keys are dropped unspawned and, as after any Stop, a fresh load starts the next tree.
/// After the spawn the host keeps the spec without its keys (K4: no reference to a key).
extension SessionHost {
    /// Spawns a tree if there is none, none is pending and the host isn't quitting or failed.
    public func start() {
        guard tree == nil, !quitting, !loadPending else { return }
        pending?.cancel()
        pending = nil
        let brain: BrainLocation
        switch locate() {
        case .failure:
            pendingGrant = nil  // F120: a failure before the spawn drops the grant
            return publish(phase: .failed(.noBrain))
        case .success(let found):
            brain = found
        }
        generation += 1
        let current = generation
        loadPending = true
        stopDuringLoad = false
        publish(phase: .starting)
        switch keys.delivery {
        case .inline:
            keys.load { [weak self] loaded in self?.keysLoaded(loaded, brain: brain, generation: current) }
        case .anyQueue:
            let queue = queue
            keys.load { [weak self] loaded in
                guard let self else { return }
                queue.async {
                    dispatchPrecondition(condition: .onQueue(queue))
                    self.keysLoaded(loaded, brain: brain, generation: current)
                }
            }
        }
    }

    func keysLoaded(_ loaded: KeySet, brain: BrainLocation, generation current: Int) {
        guard current == generation, loadPending else { return }
        loadPending = false
        record(loaded.facts)
        if case .failed = snapshot.phase { return }
        guard !quitting, tree == nil else { return }
        if stopDuringLoad {  // L4: Stop came first; like any Stop, the next tree gets a fresh load
            stopDuringLoad = false
            return start()
        }
        let env = BrainEnvironment(from: appEnvironment, keys: loaded)
        if let grant = pendingGrant {  // F120: consumed by this spawn only
            pendingGrant = nil
            return spawn(SessionSpec(brain: brain, env: env, grant: grant))
        }
        spawn(SessionSpec(brain: brain, env: env))
    }

    /// F154 (§ 0.6, § 0.10): after a saved setup or "Try again", the next tree reads the routing file and the
    /// keychain afresh. A tree or a pending load is stopped (the R1a/L4 path then spawns with a fresh load); in
    /// `.failed` it is `retry()` (item 8: `start()` alone keeps the crash guard); otherwise a spawn now.
    public func reload() {
        guard !quitting else { return }
        if case .failed = snapshot.phase { return retry() }
        stop()
        start()
    }

    private func spawn(_ spec: SessionSpec) {
        let launched: Launched
        do {
            launched = try launcher.launch(spec)
        } catch {
            return unexplainedExit()
        }
        spawned += 1
        let tree = Tree(
            pid: launched.pid, stop: makeStop(launched.stopWrite), channel: makeChannel(launched.channel),
            spec: spec.withoutKeys())
        self.tree = tree
        tree.channel.start(
            onMessage: { [weak self, weak tree] message in
                guard let self, let tree else { return }
                self.received(message, from: tree)
            },
            onInvalid: { [weak self, weak tree] in
                guard let self, let tree, self.tree === tree else { return }
                self.stop()
            },
            onClosed: {})
        tree.exitWatch = launcher.watchExit(launched.pid, queue: queue) { [weak self, weak tree] in
            guard let self, let tree else { return }
            self.leaderExited(tree)
        }
        tree.timers.append(
            scheduler.after(timing.readyTimeout) { [weak self, weak tree] in
                guard let self, let tree, !tree.ready, !tree.gone, self.tree === tree else { return }
                self.recordCrash()  // ready never came: counted, then stopped like any other stop
                self.stop()
            })
        publish(phase: .starting)
    }
}
