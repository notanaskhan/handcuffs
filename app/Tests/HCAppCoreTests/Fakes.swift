import Darwin
import Dispatch
import Foundation

@testable import HCAppCore

/// F101 test fakes for SessionHost: manual time, a scripted launcher and process group, recording stop line and
/// channel. Everything runs on the test's thread (the host's queue is only used by the real channel/launcher,
/// which these fakes replace), so a test drives time and events directly. One shared call log orders them.
final class Log: @unchecked Sendable {
    private let lock = NSLock()
    private var entries: [String] = []

    func add(_ entry: String) { lock.withLock { entries.append(entry) } }
    var all: [String] { lock.withLock { entries } }
    func clear() { lock.withLock { entries.removeAll() } }
}

final class FakeScheduler: Scheduler, HostClock, @unchecked Sendable {
    private(set) var now = 0.0
    private var jobs: [(at: Double, seq: Int, token: Cancellable, work: @Sendable () -> Void)] = []
    private var seq = 0

    func after(_ seconds: Double, _ work: @escaping @Sendable () -> Void) -> Cancellable {
        let token = Cancellable()
        seq += 1
        jobs.append((now + max(0, seconds), seq, token, work))
        return token
    }

    /// Runs every job due up to `now + seconds`, in time order (jobs added while running are honoured).
    func advance(_ seconds: Double) {
        let end = now + seconds
        while let next = jobs.filter({ $0.at <= end }).min(by: { ($0.at, $0.seq) < ($1.at, $1.seq) }) {
            jobs.removeAll { $0.seq == next.seq }
            now = max(now, next.at)
            if !next.token.isCancelled { next.work() }
        }
        now = end
    }
}

final class FakeStop: StopWriting, @unchecked Sendable {
    let log: Log
    private(set) var writes = 0
    private(set) var closed = false

    init(log: Log) { self.log = log }

    func writeStop() {
        writes += 1
        log.add("stop-byte")
    }

    func close() { closed = true }
}

final class FakeChannel: ChannelEnd, @unchecked Sendable {
    let log: Log
    private(set) var sent: [AppChannelCodec.AppMessage] = []
    private(set) var closed = false
    private(set) var shutDown = false
    var onMessage: ((AppChannelCodec.BrainMessage) -> Void)?
    var onInvalid: (() -> Void)?

    init(log: Log) { self.log = log }

    func start(
        onMessage: @escaping @Sendable (AppChannelCodec.BrainMessage) -> Void,
        onInvalid: @escaping @Sendable () -> Void, onClosed: @escaping @Sendable () -> Void
    ) {
        self.onMessage = onMessage
        self.onInvalid = onInvalid
    }

    var refuse = false  // F180: the outbox is full

    @discardableResult
    func send(_ message: AppChannelCodec.AppMessage) -> Bool {
        if refuse { return false }
        sent.append(message)
        log.add("channel \(message)")
        return true
    }

    func shutdownWrite() {
        shutDown = true
        log.add("shutdown")
    }

    func close() { closed = true }

    func deliver(_ message: AppChannelCodec.BrainMessage) { onMessage?(message) }

    func state(
        _ phase: AppChannelCodec.Phase, seq: Int64, mode: Mode = .rehearsal, app: String? = nil
    ) {
        deliver(
            .state(
                AppChannelCodec.State(
                    seq: seq, phase: phase, mode: mode, agentID: "agt_cli", agentName: "cli",
                    app: app.map { AppChannelCodec.AppInfo(bundleID: "com.example.app", name: $0) })))
    }
}

/// The process group of each spawned pid: alive members, whether the leader exited, signals received.
final class FakeGroup: GroupControl, @unchecked Sendable {
    let log: Log
    var alive: [pid_t: Bool] = [:]  // the group has a live member besides (or including) the leader
    var leaderGone: [pid_t: Bool] = [:]
    var reaped: [pid_t] = []
    var exitCode: [pid_t: Int32] = [:]
    /// What a signal does: by default TERM and KILL empty the group.
    var obeys: Set<Int32> = [SIGTERM, SIGKILL]
    /// Called when an obeyed signal ends the group (the rig makes the leader's exit fire).
    var onKilled: (pid_t) -> Void = { _ in }

    init(log: Log) { self.log = log }

    func probeErrno(_ pgid: pid_t) -> Int32 {
        if alive[pgid] ?? false { return 0 }
        return reaped.contains(pgid) ? ESRCH : EPERM  // only the unreaped zombie leader left (Rev 3)
    }

    func send(_ sig: Int32, toGroup pgid: pid_t) {
        log.add("signal \(sig == SIGTERM ? "TERM" : sig == SIGKILL ? "KILL" : String(sig)) \(pgid)")
        if obeys.contains(sig) {
            alive[pgid] = false
            onKilled(pgid)
        }
    }

    func reap(_ pid: pid_t) -> Int32? {
        reaped.append(pid)
        log.add("reap \(pid)")
        return exitCode[pid] ?? 0
    }
}

final class FakeLauncher: ProcessLauncher, @unchecked Sendable {
    let log: Log
    let group: FakeGroup
    var nextPid: pid_t = 500
    var fail = false
    private(set) var specs: [SessionSpec] = []
    private(set) var stops: [FakeStop] = []
    private(set) var channels: [FakeChannel] = []
    private var exits: [pid_t: () -> Void] = [:]

    init(log: Log, group: FakeGroup) {
        self.log = log
        self.group = group
    }

    func launch(_ spec: SessionSpec) throws -> Launched {
        if fail { throw RealSpawnLauncher.LaunchError.spawn(EAGAIN) }
        nextPid += 1
        specs.append(spec)
        group.alive[nextPid] = true
        log.add("spawn \(nextPid)")
        return Launched(pid: nextPid, channel: nextPid, stopWrite: nextPid)
    }

    func watchExit(_ pid: pid_t, queue: DispatchQueue, _ handler: @escaping @Sendable () -> Void)
        -> Cancellable
    {
        exits[pid] = handler
        return Cancellable()
    }

    /// The leader exits; `clientLingers` keeps a member alive (the group isn't empty yet).
    func exit(_ pid: pid_t, code: Int32 = 0, clientLingers: Bool = false) {
        group.exitCode[pid] = code
        group.alive[pid] = clientLingers
        exits[pid]?()
    }

    func makeStop(_ fd: Int32) -> StopWriting {
        let stop = FakeStop(log: log)
        stops.append(stop)
        return stop
    }

    func makeChannel(_ fd: Int32) -> ChannelEnd {
        let channel = FakeChannel(log: log)
        channels.append(channel)
        return channel
    }

    var lastPid: pid_t { nextPid }
    var channel: FakeChannel { channels.last! }
    var stop: FakeStop { stops.last! }
}

/// A host on fakes, with every snapshot recorded.
final class Rig: @unchecked Sendable {
    let log = Log()
    let scheduler = FakeScheduler()
    let group: FakeGroup
    let launcher: FakeLauncher
    var located: Result<BrainLocation, BrainLocator.Refusal> = .success(BrainLocation(path: "/opt/hc/bin/hc"))
    private(set) var snapshots: [SessionHost.Snapshot] = []
    private(set) var host: SessionHost!
    var replies = 0
    /// ADR 0063 amendment: the fake Secure Event Input switch the host reads at each publish.
    var secureTyping = false

    init(
        environment: [String: String] = ["HOME": "/Users/test"], timing: SessionHost.Timing = .init(),
        keys: KeySource = NoKeys()
    ) {
        group = FakeGroup(log: log)
        launcher = FakeLauncher(log: log, group: group)
        let launcher = launcher
        group.onKilled = { pid in launcher.exit(pid, code: 128 + 15) }
        host = SessionHost(
            queue: DispatchQueue(label: "test.host"), launcher: launcher, group: group, scheduler: scheduler,
            locate: { [unowned self] in located }, environment: environment, keys: keys,
            makeStop: { launcher.makeStop($0) }, makeChannel: { launcher.makeChannel($0) }, timing: timing,
            secureTyping: { [unowned self] in secureTyping },
            onChange: { [unowned self] in snapshots.append($0) })
    }

    var snapshot: SessionHost.Snapshot { host.snapshot }
    var phase: SessionHost.Phase { host.snapshot.phase }
    var mode: Mode { host.snapshot.mode }

    /// Starts and brings the first tree to Ready.
    func ready() {
        host.start()
        launcher.channel.state(.ready, seq: 1)
    }

    func quit() {
        host.quit { [unowned self] _ in replies += 1 }
    }
}
