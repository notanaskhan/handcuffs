import Darwin
import Dispatch
import Foundation

/// The app's end of one tree's channel (TreeChannel; a fake in tests).
public protocol ChannelEnd: ChannelWriting {
    func start(
        onMessage: @escaping @Sendable (AppChannelCodec.BrainMessage) -> Void,
        onInvalid: @escaping @Sendable () -> Void, onClosed: @escaping @Sendable () -> Void)
}

extension TreeChannel: ChannelEnd {}

/// F101 (docs/sprints/F101.md § 0, § 3.2, Rev 2 R1/R2/R9/R10, Rev 3; ADR 0032): the supervisor of at most one
/// session tree (one brain + its client, one process group). Every method runs on `queue` (the main queue in the
/// app); nothing here blocks: process exit comes from a dispatch source, the channel is non-blocking, and time is
/// the injected scheduler.
///
/// - Stop (`stop()`): the stop-line byte first, synchronously, before anything else (M42); then `stop{}` on the
///   channel; then a watchdog: SIGTERM to the group at `stopGrace`, SIGKILL `killGrace` later.
/// - A tree is gone only when the group probe says so (Rev 3: ESRCH, or EPERM after the leader's exit fired).
///   Nothing is reaped before that, so the pgid can't be reused under a signal (rule i), and nothing signals a
///   gone group again. Then its descriptors are closed and a fresh tree is spawned (R1a), unless quitting.
/// - Exit 7 (another brain holds the run dir) is retried with backoff and never counted (R1b). Only unexplained
///   exits count toward the crash-loop guard (R2): exits after a Stop or a Quit never do.
/// - An unexpected `mode: live` raises the indicator (sticky until the group is gone) and stops the tree.
public final class SessionHost: @unchecked Sendable {
    public struct Timing: Sendable {
        public var stopGrace = 2.0
        public var killGrace = 0.5
        public var quitWait = 1.5
        public var readyTimeout = 10.0
        public var probeEvery = 0.05
        public var goneBound = 3.0
        public var crashWindow = 60.0
        public var crashLimit = 3
        public var backoff: [Double] = [1, 2, 4, 10]
        public init() {}
    }

    public enum Failure: Sendable, Equatable {
        case noBrain
        case wontStart
    }

    public enum Phase: Sendable, Equatable {
        case starting
        case ready
        case working(app: String)
        case stopping
        case failed(Failure)
        case otherSession
        case quitting
    }

    public struct Snapshot: Sendable, Equatable {
        public var phase: Phase
        public var mode: Mode
        public var agentName: String?
        public var unexpectedLive: Bool
        /// F154 (§ 0.7, D1): a key load is pending (no tree yet); the menu says so, Stop stays enabled.
        public var keysPending = false
        /// F154: the routed key's problem in the last load, and where the routed provider came from.
        public var keyIssue: KeyIssue?
        public var routing: RoutingSummary = .unknown
        /// ADR 0088: cloud speech is on in routing.toml (the menu's privacy line).
        public var cloudSpeech = false
        /// F120: what keeps Live off in the current Rehearsal tree (its last `state`), if anything.
        public var liveBlock: AppChannelCodec.LiveBlock?
        /// F188 (1.6): the brain's Sends and Spends labels, once a tree reported them (the menu's labels line).
        public var labels: AppChannelCodec.Labels?
        /// F120: why the last Live attempt didn't turn on (a `live_refused` tree's block), until the next one.
        public var liveRefused: AppChannelCodec.LiveBlock?
        /// F120 / ADR 0063: the session wants Live (a standing grant: the next spawn is Live-capable).
        public var liveRequested = false
        /// ADR 0063 amendment: the user chose Rehearsal in the panel (never resumed by itself), until a grant.
        public var rehearsalChosen = false
        /// ADR 0063 amendment: Secure Event Input is on in some app, as read at the last publish.
        public var secureTyping = false
        /// ADR 0063 amendment: the current tree reported `mode: live` (the brain armed), not just spawned Live.
        public var liveConfirmed = false

        public init(phase: Phase, mode: Mode, agentName: String?, unexpectedLive: Bool) {
            self.phase = phase
            self.mode = mode
            self.agentName = agentName
            self.unexpectedLive = unexpectedLive
        }

        /// Before any tree: starting, Rehearsal, no agent yet.
        public static let initial = Snapshot(
            phase: .starting, mode: .rehearsal, agentName: nil, unexpectedLive: false)
    }

    /// Confined to the host's queue, like the host itself.
    final class Tree: @unchecked Sendable {
        let pid: pid_t
        let stop: StopWriting
        let channel: ChannelEnd
        var facts: TreeFacts
        /// F107 (K4): what was spawned, without its keys.
        let spec: SessionSpec
        var lastSeq: Int64 = -1
        var ready = false
        var ended: AppChannelCodec.EndReason?
        var leaderExited = false
        var exitedAt = 0.0
        var gone = false
        var stopIssued = false
        var quitIssued = false
        var lastLiveBlock: AppChannelCodec.LiveBlock?
        var timers: [Cancellable] = []
        var exitWatch: Cancellable?

        init(pid: pid_t, stop: StopWriting, channel: ChannelEnd, spec: SessionSpec) {
            self.pid = pid
            self.stop = stop
            self.channel = channel
            self.spec = spec
            facts = TreeFacts(spec: spec)
        }
    }

    let queue: DispatchQueue
    let launcher: ProcessLauncher
    let group: GroupControl
    let scheduler: Scheduler & HostClock
    let locate: () -> Result<BrainLocation, BrainLocator.Refusal>
    let appEnvironment: [String: String]
    let keys: KeySource
    let makeStop: (Int32) -> StopWriting
    let makeChannel: (Int32) -> ChannelEnd
    let timing: Timing
    /// ADR 0063 amendment: whether some app has Secure Event Input on (the app passes the system's switch).
    let secureTyping: () -> Bool
    let onChange: (Snapshot) -> Void

    var tree: Tree?
    var snapshot: Snapshot
    private var crashes: [Double] = []
    private var backoffIndex = 0
    var pending: Cancellable?
    var quitting = false
    private var reply: ((Bool) -> Void)?
    /// F180: per-task messages and tree ends, for the task bar (TaskRouter.swift). Called on `queue`.
    public var onTask: ((TaskEvent) -> Void)?
    /// F102: `mic` and `heard`, for push-to-talk (HCMenuBar/PTTWiring.swift). Called on `queue`.
    public var onVoice: ((AppChannelCodec.BrainMessage) -> Void)?
    /// F153: the pop-up's cards and every hide (HCMenuBar/ConfirmWiring.swift). Called on `queue`, synchronously.
    public var onConfirm: ((ConfirmEvent) -> Void)?
    /// Every brain spawned so far (tests and the fd-count check read it).
    public internal(set) var spawned = 0
    /// F107 (R5): one key load per generation; a completion from an older one is ignored.
    var generation = 0
    var loadPending = false {
        didSet { snapshot.keysPending = loadPending }
    }
    /// F107 L4: Stop was clicked while this generation's load was pending; its keys are never spawned with.
    var stopDuringLoad = false
    /// F120 / ADR 0063: the session's standing Live grant (the launch's, or the switch's). Every spawn while it
    /// is held is Live-capable; only `goRehearsal`, a `live_refused` tree or Quit drops it.
    var liveGrant: LiveGrant? {
        didSet { snapshot.liveRequested = liveGrant != nil }
    }

    public init(
        queue: DispatchQueue, launcher: ProcessLauncher, group: GroupControl,
        scheduler: Scheduler & HostClock,
        locate: @escaping () -> Result<BrainLocation, BrainLocator.Refusal>, environment: [String: String],
        keys: KeySource = NoKeys(),
        makeStop: @escaping (Int32) -> StopWriting = { StopLine(fd: $0) },
        makeChannel: ((Int32) -> ChannelEnd)? = nil, timing: Timing = Timing(),
        secureTyping: @escaping () -> Bool = { false }, onChange: @escaping (Snapshot) -> Void
    ) {
        self.queue = queue
        self.launcher = launcher
        self.group = group
        self.scheduler = scheduler
        self.locate = locate
        appEnvironment = environment
        self.keys = keys
        self.makeStop = makeStop
        self.makeChannel = makeChannel ?? { TreeChannel(fd: $0, queue: queue) }
        self.timing = timing
        self.secureTyping = secureTyping
        self.onChange = onChange
        snapshot = .initial
    }

    // --- spawning: SessionHostSpawn.swift (F107: keys are loaded before each spawn) ---------------------

    /// The menu's Try again: clears the crash-loop guard and the no-brain state, then spawns.
    public func retry() {
        guard !quitting else { return }
        crashes.removeAll()
        if case .failed = snapshot.phase { publish(phase: .starting) }
        start()
    }

    // --- Stop ---------------------------------------------------------------------------------------------

    /// The menu's Stop. Layer 1 (the stop byte) first and synchronously; with no tree it does nothing.
    /// ADR 0063: a Stop ends the tree at once but keeps the session's mode (a Live session's next tree is Live).
    public func stop() {
        stopTree()
    }

    func stopTree() {
        onConfirm?(.hideAll)  // F153: every card is gone before the stop byte (Rev 2.1 R8)
        guard let tree, !tree.gone else {
            if loadPending { stopDuringLoad = true }  // F107 L4: no tree yet; drop the pending load's keys
            return
        }
        tree.stop.writeStop()
        // Security review MEDIUM: only an armed watchdog makes a repeat Stop a byte-only no-op; never the phase
        // or other pending timers (a ready timeout during "Stopping…" must still escalate).
        if tree.stopIssued && termAt[ObjectIdentifier(tree)] != nil { return }
        tree.stopIssued = true
        tree.channel.send(.stop)
        if !quitting { publish(phase: .stopping) }
        armWatchdog(tree, termIn: timing.stopGrace)
    }

    private var termAt: [ObjectIdentifier: Double] = [:]

    /// TERM at `now + termIn` (or earlier, if one is already set sooner), KILL `killGrace` after it.
    private func armWatchdog(_ tree: Tree, termIn: Double) {
        let key = ObjectIdentifier(tree)
        let when = scheduler.now + termIn
        if let existing = termAt[key], existing <= when { return }
        termAt[key] = when
        tree.timers.append(
            scheduler.after(termIn) { [weak self, weak tree] in
                guard let self, let tree, self.termAt[key] == when else { return }
                self.sendSignal(tree, SIGTERM)
            })
        tree.timers.append(
            scheduler.after(termIn + timing.killGrace) { [weak self, weak tree] in
                guard let self, let tree, self.termAt[key] == when else { return }
                self.sendSignal(tree, SIGKILL)
            })
    }

    /// Rule (i)/(ii): only a tree not yet confirmed gone (its leader still unreaped), and only after a fresh
    /// probe that says alive. A probe that says gone finishes the tree instead; nothing is sent.
    private func sendSignal(_ tree: Tree, _ sig: Int32) {
        guard !tree.gone else { return }
        if probeGone(tree) { return finish(tree) }
        group.send(sig, toGroup: tree.pid)
        if sig == SIGKILL { pollGone(tree, force: true) }
    }

    // --- the tree ending ----------------------------------------------------------------------------------

    func received(_ message: AppChannelCodec.BrainMessage, from tree: Tree) {
        guard self.tree === tree, !tree.gone else { return }
        switch message {
        case .ended(let reason):
            onConfirm?(.hideAll)
            tree.ended = reason
            if !quitting { publish(phase: .stopping) }
            // Security review LOW: a brain that says it ended and then hangs is TERMed like a stopped one.
            armWatchdog(tree, termIn: timing.stopGrace)
        case .state(let state):
            guard state.seq > tree.lastSeq else { return }
            tree.lastSeq = state.seq
            tree.facts.saw(mode: state.mode)
            tree.lastLiveBlock = state.liveBlock ?? tree.lastLiveBlock
            // F120: only a Rehearsal tree's block disables the switch; a Live tree's explains its refusal.
            if !tree.facts.liveCapable { snapshot.liveBlock = state.liveBlock }
            snapshot.agentName = AgentName.shown(id: state.agentID, name: state.agentName)
            if let labels = state.labels { snapshot.labels = labels }
            if state.mode == .live && !tree.facts.liveCapable {
                snapshot.unexpectedLive = true
                stop()
                return publish(phase: .stopping)
            }
            if state.phase == .ready || state.phase == .working {
                tree.ready = true
                backoffIndex = 0
            }
            guard !quitting, !tree.stopIssued else { return publish(phase: snapshot.phase) }
            switch state.phase {
            case .starting: publish(phase: .starting)
            case .ready: publish(phase: .ready)
            case .working: publish(phase: .working(app: state.app?.name ?? "?"))
            case .stopping: publish(phase: .stopping)
            }
        case .progress, .result: onTask?(.brain(message))  // F180: to the task bar (TaskRouter.swift)
        case .mic, .heard: onVoice?(message)  // F102: to push-to-talk (PTTWiring)
        case .confirmShow(let show): onConfirm?(.show(show))  // F153: to the pop-up (ConfirmWiring)
        case .confirmClose(let card, let reason): onConfirm?(.close(card: card, reason: reason))
        }
    }

    func leaderExited(_ tree: Tree) {
        guard !tree.leaderExited else { return }
        tree.leaderExited = true
        tree.exitedAt = scheduler.now
        pollGone(tree, force: false)
    }

    private func probeGone(_ tree: Tree) -> Bool {
        GroupProbe.state(errno: group.probeErrno(tree.pid), leaderExited: tree.leaderExited) == .gone
    }

    /// Probes now and every `probeEvery` until gone. Past `goneBound` after the leader's exit, the watchdog is
    /// armed (TERM now) for whatever is left (a client that outlived its brain).
    private func pollGone(_ tree: Tree, force: Bool) {
        guard !tree.gone else { return }
        if probeGone(tree) { return finish(tree) }
        if tree.leaderExited && scheduler.now - tree.exitedAt >= timing.goneBound {
            armWatchdog(tree, termIn: 0)
        }
        tree.timers.append(
            scheduler.after(timing.probeEvery) { [weak self, weak tree] in
                guard let self, let tree else { return }
                self.pollGone(tree, force: force)
            })
    }

    /// The group is gone: reap the leader, close the app's ends, then classify and respawn (or end the quit).
    private func finish(_ tree: Tree) {
        guard !tree.gone else { return }
        tree.gone = true
        onConfirm?(.hideAll)
        for timer in tree.timers { timer.cancel() }
        tree.exitWatch?.cancel()
        termAt[ObjectIdentifier(tree)] = nil
        let code = group.reap(tree.pid)
        tree.channel.close()
        tree.stop.close()
        if self.tree === tree { self.tree = nil }
        snapshot.liveBlock = nil  // the next tree reports its own
        onTask?(.treeEnded(tree.ended, stopIssued: tree.stopIssued || tree.quitIssued))
        if liveEnded(tree) { return quitting ? answer() : start() }
        snapshot.unexpectedLive = snapshot.unexpectedLive && quitting
        if quitting { return answer() }
        if tree.stopIssued || tree.quitIssued {
            // A Stop never counts; a ready timeout (counted when it fired) may have reached the limit.
            let recent = crashes.filter { scheduler.now - $0 < timing.crashWindow }
            if recent.count >= timing.crashLimit { return publish(phase: .failed(.wontStart)) }
            return start()
        }
        if code == 7 { return backOff() }
        if !tree.ready || tree.ended == nil {
            return unexplainedExit()
        }
        start()
    }

    func recordCrash() {
        let now = scheduler.now
        crashes = crashes.filter { now - $0 < timing.crashWindow } + [now]
    }

    func unexplainedExit() {
        recordCrash()
        if crashes.count >= timing.crashLimit { return publish(phase: .failed(.wontStart)) }
        start()
    }

    private func backOff() {
        let delays = timing.backoff
        let delay = delays[min(backoffIndex, delays.count - 1)]
        backoffIndex += 1
        publish(phase: .otherSession)
        pending = scheduler.after(delay) { [weak self] in self?.start() }
    }

    // --- Quit ---------------------------------------------------------------------------------------------

    /// QuitSequence (§ 0.4, Rev 2 R10): stop byte (unless a Stop already wrote it), `bye`, SHUT_WR, then the
    /// group is TERMed at `quitWait` (or earlier if a Stop's watchdog is sooner) and KILLed `killGrace` later.
    /// `reply(true)` is called exactly once: when the group is gone, or at the hard cap. Never a respawn.
    public func quit(reply: @escaping (Bool) -> Void) {
        guard !quitting else { return }
        quitting = true
        liveGrant = nil
        onConfirm?(.hideAll)
        self.reply = reply
        pending?.cancel()
        pending = nil
        publish(phase: .quitting)
        guard let tree, !tree.gone else { return answer() }
        tree.quitIssued = true
        if !tree.stopIssued { tree.stop.writeStop() }
        tree.channel.send(.bye)
        tree.channel.shutdownWrite()
        armWatchdog(tree, termIn: timing.quitWait)
        let cap =
            min(termAt[ObjectIdentifier(tree)] ?? timing.quitWait, scheduler.now + timing.quitWait)
            - scheduler.now + timing.killGrace + 0.1
        _ = scheduler.after(cap) { [weak self] in self?.answer() }
    }

    func answer() {
        guard let reply else { return }
        self.reply = nil
        reply(true)
    }
}
