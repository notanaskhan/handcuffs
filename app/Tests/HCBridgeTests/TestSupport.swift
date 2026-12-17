import Darwin
import Foundation
import HCProtocol
import Synchronization
import Testing

@testable import HCBridge

struct TestTimeout: Error {}

/// Polls `condition` in real time (5 ms steps) for up to `seconds`.
func eventually(_ seconds: Double = 3, _ condition: () -> Bool) async throws {
    let end = Date().addingTimeInterval(seconds)
    while !condition() {
        guard Date() < end else { throw TestTimeout() }
        try await Task.sleep(for: .milliseconds(5))
    }
}

/// A clock moved by hand. With `autoAdvance`, every sleep jumps time to its deadline and is recorded.
final class FakeClock: BridgeClock {
    private struct Sleeper {
        let id: Int
        let deadline: Duration
        let continuation: CheckedContinuation<Void, Never>
    }

    private struct State {
        var now: Duration = .zero
        var nextID = 0
        var sleepers: [Sleeper] = []
        var cancelled: Set<Int> = []
        var recorded: [Duration] = []
    }

    private let state = Mutex(State())
    let autoAdvance: Bool

    init(autoAdvance: Bool = false) {
        self.autoAdvance = autoAdvance
    }

    var now: Duration { state.withLock { $0.now } }
    var recordedSleeps: [Duration] { state.withLock { $0.recorded } }
    var sleeperCount: Int { state.withLock { $0.sleepers.count } }

    func sleep(until deadline: Duration) async {
        if autoAdvance {
            state.withLock {
                $0.recorded.append(deadline - $0.now)
                $0.now = max($0.now, deadline)
            }
            return
        }
        let id = state.withLock {
            $0.nextID += 1
            return $0.nextID
        }
        await withTaskCancellationHandler {
            await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
                let resumeNow = state.withLock {
                    if deadline <= $0.now || $0.cancelled.contains(id) { return true }
                    $0.sleepers.append(Sleeper(id: id, deadline: deadline, continuation: continuation))
                    return false
                }
                if resumeNow { continuation.resume() }
            }
        } onCancel: {
            let sleeper = state.withLock { state -> Sleeper? in
                state.cancelled.insert(id)
                guard let index = state.sleepers.firstIndex(where: { $0.id == id }) else { return nil }
                return state.sleepers.remove(at: index)
            }
            sleeper?.continuation.resume()
        }
    }

    func advance(by duration: Duration) {
        let due = state.withLock { state -> [Sleeper] in
            state.now += duration
            let now = state.now
            let due = state.sleepers.filter { $0.deadline <= now }
            state.sleepers.removeAll { $0.deadline <= now }
            return due
        }
        for sleeper in due { sleeper.continuation.resume() }
    }

    func waitForSleepers(_ count: Int) async throws {
        try await eventually { self.sleeperCount >= count }
    }

    deinit {
        for sleeper in state.withLock({ $0.sleepers }) { sleeper.continuation.resume() }
    }
}

/// Real continuous time slowed down by `scale`: `now` reports elapsed wall time ÷ `scale`, and
/// `sleep(until:)` waits until origin + deadline × `scale`. Tests against a real listener use it so the
/// product's deadlines (hello timeout, connector deadline) stretch in wall time under heavy machine load,
/// while the code path is the same as with `ContinuousBridgeClock`.
struct ScaledBridgeClock: BridgeClock {
    let scale: Int
    private let origin: ContinuousClock.Instant

    init(scale: Int = 4) {
        precondition(scale >= 1, "scale must be at least 1")
        self.scale = scale
        origin = ContinuousClock.now
    }

    var now: Duration { (ContinuousClock.now - origin) / scale }

    func sleep(until deadline: Duration) async {
        try? await Task.sleep(until: origin + deadline * scale, clock: .continuous)
    }
}

/// Collects callbacks from a bridge.
final class Recorder: Sendable {
    let queue = DispatchQueue(label: "test.callbacks")
    private let messages = Mutex<[HCMessage]>([])
    private let losses = Mutex<[PeerLostReason]>([])

    var received: [HCMessage] { messages.withLock { $0 } }
    var lost: [PeerLostReason] { losses.withLock { $0 } }

    /// `peerTimeout` defaults to an hour here: the F021 tests drive the fake clock past 1 s without brain
    /// heartbeats. The F033 liveness tests pass the production 1 s explicitly.
    func options(
        token: SessionToken = Fixture.token, clock: any BridgeClock, expectedPID: pid_t = getpid(),
        parentPID: pid_t? = nil, peerTimeout: Duration = .seconds(3600)
    ) -> BridgeOptions {
        var options = BridgeOptions(
            expectedPID: expectedPID, token: token, clock: clock, callbackQueue: queue,
            onMessage: { [self] message in messages.withLock { $0.append(message) } },
            onPeerLost: { [self] reason in losses.withLock { $0.append(reason) } })
        // In tests the "brain" is this process, so the parent is whatever the test says it is.
        let parent = parentPID ?? expectedPID
        options.parentPID = { parent }
        options.peerTimeout = peerTimeout
        return options
    }

    /// Waits a little, then checks `onPeerLost` fired exactly once.
    func expectLostOnce(_ reason: PeerLostReason) async throws {
        try await eventually { !self.lost.isEmpty }
        try await Task.sleep(for: .milliseconds(50))
        #expect(lost == [reason])
    }
}

/// The test's end of a socket: line reads with a real-time timeout, raw writes.
final class PeerEnd: @unchecked Sendable {
    let fd: Int32
    private var pending: [UInt8] = []
    private var closed = false

    /// Every test-side fd gets F_SETNOSIGPIPE: a write after the bridge closed returns EPIPE instead of
    /// killing the test process.
    init(fd: Int32) {
        self.fd = fd
        _ = fcntl(fd, F_SETNOSIGPIPE, 1)
    }

    deinit { close() }

    func close() {
        guard !closed else { return }
        closed = true
        Darwin.close(fd)
    }

    func write(_ text: String) {
        write(Data(text.utf8))
    }

    func write(_ data: Data) {
        var offset = 0
        data.withUnsafeBytes { raw in
            while offset < raw.count {
                let written = Darwin.write(fd, raw.baseAddress! + offset, raw.count - offset)
                if written <= 0 { return }
                offset += written
            }
        }
    }

    enum ReadResult: Equatable {
        case line(Data)
        case eof
        case timeout
    }

    /// Blocking reads run on a GCD thread, never on the cooperative pool (which would starve the bridge).
    func readLine(timeout: Double = 3) async -> ReadResult {
        await withCheckedContinuation { continuation in
            DispatchQueue.global().async {
                continuation.resume(returning: self.readLineSync(timeout: timeout))
            }
        }
    }

    func readMessage(timeout: Double = 3) async throws -> HCMessage? {
        guard case .line(let line) = await readLine(timeout: timeout) else { return nil }
        return try HCMessage.decode(line: line)
    }

    /// The next `\n`-terminated line, EOF, or timeout. Blocking: only for plain threads.
    func readLineSync(timeout: Double = 3) -> ReadResult {
        let end = Date().addingTimeInterval(timeout)
        while true {
            if let newline = pending.firstIndex(of: 0x0A) {
                let line = Data(pending[...newline])
                pending.removeFirst(newline + 1)
                return .line(line)
            }
            let remaining = end.timeIntervalSinceNow
            guard remaining > 0 else { return .timeout }
            var poller = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
            guard poll(&poller, 1, Int32(max(1, remaining * 1000))) > 0 else { continue }
            var buffer = [UInt8](repeating: 0, count: 65536)
            let count = Darwin.read(fd, &buffer, buffer.count)
            if count <= 0 { return .eof }
            pending.append(contentsOf: buffer[0..<count])
        }
    }

    /// Reads (and drops) lines such as heartbeats until EOF or `timeout`, so a scripted listener holds the
    /// connection open until the bridge closes it, however late a loaded machine gets there.
    func drainUntilClosed(timeout: Double = 30) {
        let end = Date().addingTimeInterval(timeout)
        while case .line = readLineSync(timeout: max(0.001, end.timeIntervalSinceNow)) {}
    }

    func readMessageSync(timeout: Double = 3) throws -> HCMessage? {
        guard case .line(let line) = readLineSync(timeout: timeout) else { return nil }
        return try HCMessage.decode(line: line)
    }
}

/// While a process is being spawned, the child briefly holds a copy of every open fd, even ones closed
/// on exec. A test that closes one end of a pipe or socket and then expects the other end to see no
/// reader would race that copy. Spawns, and each close-then-probe, hold this lock so they never overlap.
let spawnGate = Mutex(())

/// A connected socketpair: the bridge end and the test's end.
func makeSocketPair() -> (bridge: Int32, peer: PeerEnd) {
    var fds: [Int32] = [0, 0]
    let result = socketpair(AF_UNIX, SOCK_STREAM, 0, &fds)
    precondition(result == 0, "socketpair failed")
    return (fds[0], PeerEnd(fd: fds[1]))
}

enum Fixture {
    static let tokenValue = String(repeating: "ab", count: 32)
    static let token = try! SessionToken(validating: tokenValue)
    static let key = String(repeating: "fe", count: 32)
    static let otherKey = String(repeating: "01", count: 32)

    static let repo = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()

    /// A valid fixture line (protocol/fixtures/valid/<name>.json) with a trailing `\n`.
    static func line(_ name: String) -> String {
        let url = repo.appendingPathComponent("protocol/fixtures/valid/\(name).json")
        let text = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
        return text.trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
    }

    static func helloOk(key: String = key) -> String {
        line("hello_ok").replacingOccurrences(of: String(repeating: "fedcba9876543210", count: 4), with: key)
    }

    static func helloErr(_ code: String) -> String {
        line("hello_err").replacingOccurrences(of: "\"bad_token\"", with: "\"\(code)\"")
    }
}

/// A bridge on a socketpair, started and past `hello_ok`.
struct Session {
    let bridge: Bridge
    let peer: PeerEnd
    let recorder: Recorder
    let clock: FakeClock

    static func connected(
        clock: FakeClock = FakeClock(), key: String = Fixture.key, peerTimeout: Duration = .seconds(3600)
    ) async throws -> Session {
        let (fd, peer) = makeSocketPair()
        let recorder = Recorder()
        let bridge = Bridge(
            connectedFD: fd, options: recorder.options(clock: clock, peerTimeout: peerTimeout))
        async let started: Void = bridge.start()
        let hello = try #require(try await peer.readMessage())
        #expect(hello.type == .hello)
        peer.write(Fixture.helloOk(key: key))
        try await started
        return Session(bridge: bridge, peer: peer, recorder: recorder, clock: clock)
    }
}
