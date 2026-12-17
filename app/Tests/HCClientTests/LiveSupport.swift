import Dispatch
import Foundation
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

/// F036 test support: a `SessionGuard` with a `LiveArming`, journaled to a temp held-input file that writes only
/// while Live (as in ClientApp), a manual delayed-retry timer, and a `LiveHandler` whose replies are recorded.
/// No CGEvent, no TCC, no real exit.
final class LiveRig: @unchecked Sendable {
    let book = Ledgerbook()
    let latch = StopLatch()
    let arming = LiveArming()
    let sink: FakeEventSink
    let dir = TempDir()
    let store: HeldInputStore
    let ledger: HeldLedger
    let guardian: SessionGuard
    let timers = ManualTimers()
    let replies = Replies()
    var health: StopTapHealth = .ok
    var trusted = true
    /// F179 (d): what the pre-act reach check answers, and how often it was asked.
    var reachable = true
    private(set) var reachChecks = 0
    /// Runs inside `armRefusal()` (a test can stop or change the tap there, as a race would).
    var duringRefusal: (@Sendable () -> Void)?
    private(set) var refusalCalls = 0
    private let lock = NSLock()
    static let writer = HeldInputContents.Writer(pid: 888, startMs: 2_000)
    static let fileName = HeldInputStore.name(writer: writer)

    init() {
        let (book, latch, arming) = (book, latch, arming)
        sink = FakeEventSink(onPost: { event in book.add("\(describeUp(event)) latched=\(latch.isStopped)") })
        store = HeldInputStore(directory: dir.path)
        let journal = HeldInputJournal(
            store: store, writer: Self.writer, isLive: { arming.isLive },
            identity: { _ in AppIdentity(bundle: "com.example.Sample", launchMs: 5) })
        ledger = StopRelease.ledger(
            sink: sink, latch: latch, processStart: FakeProcessStarts.alwaysRunning, journal: journal)
        let timers = timers
        guardian = SessionGuard(
            latch: latch, ledger: ledger, log: { book.add("log \($0)") },
            tell: { book.add("tell \($0.rawValue)") }, exit: { book.add("exit \($0)") },
            pause: { book.add("pause \($0)") }, arming: arming,
            schedule: { delay, work in timers.add(delay, work) })
        guardian.attach(close: { book.add("close") })
    }

    lazy var handler: LiveHandler = {
        let replies = replies
        let guardian = guardian
        return LiveHandler(
            latch: latch, arming: arming,
            armRefusal: { [unowned self] in self.refusal() },
            trusted: { [unowned self] in self.lock.withLock { self.trusted } },
            send: { replies.add($0) }, disarmed: { guardian.disarmed() },
            reachable: { [unowned self] _ in
                self.lock.withLock {
                    self.reachChecks += 1
                    return self.reachable
                }
            },
            log: { [book] in book.add("log \($0)") },
            clock: { 1 })
    }()

    private func refusal() -> StopTapRefusal? {
        let hook = lock.withLock { () -> (@Sendable () -> Void)? in
            refusalCalls += 1
            return duringRefusal
        }
        hook?()
        return StopTapMonitor.refusal(for: lock.withLock { health })
    }

    func setHealth(_ health: StopTapHealth) { lock.withLock { self.health = health } }

    /// Runs `body` on a queue that is not the guard queue (as the bridge callback queue is), then waits for
    /// the guard queue to finish what it scheduled.
    func onBridge(_ body: @escaping @Sendable () -> Void) {
        let done = DispatchSemaphore(value: 0)
        DispatchQueue(label: "test.bridge").async {
            body()
            done.signal()
        }
        done.wait()
        guardian.queue.sync {}
    }

    func arm(id: String = "msg_armarmarm0001") -> HCMessage {
        HCMessage(id: id, agent: HCMessage.sessionAgent, tsNs: 1, body: .arm(ArmBody()))
    }

    func disarm(_ reason: DisarmReason = .user) throws -> HCMessage {
        let line = WireFixture.line("disarm").replacingOccurrences(
            of: #""reason":"[a-z]+""#, with: #""reason":"\#(reason.rawValue)""#, options: .regularExpression)
        return try HCMessage.decode(line: Data(line.utf8))
    }

    func act(id: String = "act_0000000000000000000001") throws -> HCMessage {
        var message = try WireFixture.message("act--press")
        guard case .act(var body) = message.body else { throw LiveRigError.noAct }
        body.actionId = id
        message.body = .act(body)
        return message
    }

    /// cmd↓ then shift↓ on pid 4242 (journaled only while Live).
    func holdCmdShift() {
        #expect(ledger.down(.modifier(.command), pid: 4242, agent: testAgent) == .posted)
        #expect(ledger.down(.modifier(.shift), pid: 4242, agent: testAgent) == .posted)
    }
}

enum LiveRigError: Error { case noAct }

/// The delayed-retry timer, fired by hand.
final class ManualTimers: @unchecked Sendable {
    private let lock = NSLock()
    private var pending: [(TimeInterval, @Sendable () -> Void)] = []

    func add(_ delay: TimeInterval, _ work: @escaping @Sendable () -> Void) {
        lock.withLock { pending.append((delay, work)) }
    }

    var delays: [TimeInterval] { lock.withLock { pending.map(\.0) } }

    /// Runs every pending timer (the work hops onto the guard queue itself).
    func fireAll() {
        let all = lock.withLock { () -> [(TimeInterval, @Sendable () -> Void)] in
            defer { pending = [] }
            return pending
        }
        for (_, work) in all { work() }
    }
}

/// What the handler sent, in order.
final class Replies: @unchecked Sendable {
    private let lock = NSLock()
    private var sent: [HCMessage] = []
    var fail = false

    func add(_ message: HCMessage) -> Bool {
        lock.withLock {
            sent.append(message)
            return !fail
        }
    }

    var all: [HCMessage] { lock.withLock { sent } }

    var armResults: [ArmResultBody] {
        all.compactMap { if case .armResult(let body) = $0.body { body } else { nil } }
    }

    var actResults: [ActResultBody] {
        all.compactMap { if case .actResult(let body) = $0.body { body } else { nil } }
    }
}
