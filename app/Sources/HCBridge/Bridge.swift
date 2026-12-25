import Darwin
import Dispatch
import Foundation
import HCProtocol

/// One client session with the brain over a connected AF_UNIX socket (plan § 3, ADR 0004).
///
/// - `start()` checks `LOCAL_PEERPID` before writing anything, sends `hello`, and waits for `hello_ok`.
/// - After that, brain → client lines are decoded and handed to `onMessage`; a heartbeat goes out every
///   500 ms; `onPeerLost` fires exactly once when the session ends.
/// - Liveness (F033, `Liveness.swift`): no brain `heartbeat` for `peerTimeout` (1 s, two missed) ends the
///   session with `.heartbeatMissed`, after the socket has been drained once.
/// - One serial queue owns all state. The socket is non-blocking; writes that don't fit go to a buffer
///   drained by a `DispatchSourceWrite`. The buffer is capped at 8 MiB: overflowing it closes the session,
///   so a `stop` queued behind it is lost. Callers treat that close as peer lost and stop locally.
/// - A Bridge is single-use: once closed it never reconnects. The caller stops and releases it.
public final class Bridge: @unchecked Sendable, CustomStringConvertible, CustomReflectable {
    enum State {
        case idle
        case handshaking(CheckedContinuation<Result<Void, BridgeError>, Never>)
        case connected
        case closed
    }

    let options: BridgeOptions
    let queue = DispatchQueue(label: "handcuffs.bridge")
    let fd: Int32
    // Everything below is touched only on `queue`.
    var state = State.idle
    private var setupError: BridgeError?
    var readSource: DispatchSourceRead?
    var writeSource: DispatchSourceWrite?
    var writeSuspended = true
    private var fdReleased = false
    var framer = LineFramer()
    var readBuffer = [UInt8](repeating: 0, count: 64 * 1024)
    var output: [UInt8] = []
    var outputOffset = 0
    private var badLines = 0
    /// `onMessage` calls handed to the callback queue and not yet returned.
    private var inFlight = 0
    private var ticket: RedactedSecret?
    private var heartbeatSeq: Int64 = 0
    var timers: [Task<Void, Never>] = []
    /// When the last brain `heartbeat` (or `hello_ok`) was decoded, on `options.clock`. Bridge queue only.
    var lastPeerBeat: Duration = .zero

    /// Takes ownership of a connected stream socket: sets `FD_CLOEXEC`, `SO_NOSIGPIPE` and `O_NONBLOCK`.
    /// The peer check still runs in `start()`.
    public init(connectedFD: Int32, options: BridgeOptions) {
        fd = connectedFD
        self.options = options
        do {
            try UnixSocket.configure(connectedFD, nonBlocking: true)
        } catch {
            setupError = error
        }
    }

    deinit {
        if case .handshaking(let continuation) = state { continuation.resume(returning: .failure(.closed)) }
        for timer in timers { timer.cancel() }
        if case .closed = state { return }
        releaseIO()
    }

    // MARK: - Public API (any thread)

    /// Peer check, `hello`, then waits for `hello_ok`. Throws on any failure; `.closedBeforeHello` means
    /// the brain dropped the connection without a reply (`Bridge.open` retries that one only).
    public func start() async throws(BridgeError) {
        dispatchPrecondition(condition: .notOnQueue(queue))
        let result = await withCheckedContinuation { (continuation: Continuation) in
            queue.async { self.begin(continuation) }
        }
        try result.get()
    }

    /// Queues a client → brain message. Thread-safe. Fails before `hello_ok`, after close, and when the
    /// write fails or overflows (both close the session).
    public func send(_ message: HCMessage) throws(BridgeError) {
        dispatchPrecondition(condition: .notOnQueue(queue))
        guard Self.clientToBrain.contains(message.type) else { throw .wrongDirection }
        let data: Data
        do {
            data = try message.encodeCanonical()
        } catch {
            throw .encodeFailed
        }
        let failure: BridgeError? = queue.sync {
            switch state {
            case .connected: enqueue(data)
            case .closed: .closed
            case .idle, .handshaking: .notConnected
            }
        }
        if let failure { throw failure }
    }

    /// ADR 0088: queued, unwritten output bytes. Thread-safe; never on the bridge queue.
    public func backlogBytes() -> Int {
        dispatchPrecondition(condition: .notOnQueue(queue))
        return queue.sync { output.count - outputOffset }
    }

    /// Ends the session. `onPeerLost(.localClose)` fires if it was established. Idempotent.
    public func close() {
        dispatchPrecondition(condition: .notOnQueue(queue))
        queue.sync { fail(.localClose, .closed) }
    }

    /// The gate ticket key from `hello_ok`, in memory only; nil before `hello_ok` and after close (F037).
    public func ticketKey() -> RedactedSecret? {
        queue.sync { ticket }
    }

    public var description: String { "Bridge" }
    public var customMirror: Mirror { Mirror(self, children: [], displayStyle: .class) }

    // MARK: - Handshake (on queue)

    typealias Continuation = CheckedContinuation<Result<Void, BridgeError>, Never>

    private func begin(_ continuation: Continuation) {
        guard case .idle = state else { return continuation.resume(returning: .failure(.closed)) }
        do throws(BridgeError) {
            if let setupError { throw setupError }
            // Before a single byte is written.
            try PeerCheck.verify(fd, expectedPID: options.expectedPID, parentPID: options.parentPID())
        } catch {
            state = .closed
            releaseIO()
            return continuation.resume(returning: .failure(error))
        }
        state = .handshaking(continuation)
        installSources()
        let hello = HCMessage.hello(
            tsNs: Self.timestamp(),
            body: HelloBody(
                token: options.token.secret.withValue { $0 }, clientVersion: options.clientVersion,
                minor: ProtocolVersion.minor,
                types: HCMessageType.allCases,
                permissions: Permissions(
                    accessibility: .notDetermined, screenRecording: .notDetermined,
                    inputMonitoring: .notDetermined, microphone: options.microphone()),
                capabilities: options.capabilities()))
        guard let data = try? hello.encodeCanonical() else { return fail(.localClose, .encodeFailed) }
        scheduleHelloTimeout()
        _ = enqueue(data)
    }

    private func scheduleHelloTimeout() {
        let clock = options.clock
        let deadline = clock.now + options.helloTimeout
        timers.append(
            Task { [weak self] in
                await clock.sleep(until: deadline)
                guard !Task.isCancelled, let self else { return }
                self.queue.async {
                    if case .handshaking = self.state { self.fail(.localClose, .helloTimeout) }
                }
            })
    }

    private func handleFirst(_ line: Data) {
        guard case .handshaking(let continuation) = state else { return }
        guard let message = try? HCMessage.decode(line: line) else { return fail(.framing, .malformedReply) }
        switch message.body {
        case .helloOk(let body):
            guard body.minor == ProtocolVersion.minor else { return fail(.localClose, .versionMismatch) }
            ticket = RedactedSecret(body.ticketKey)
            state = .connected
            cancelTimers()
            startHeartbeat()
            startWatchdog()
            continuation.resume(returning: .success(()))
        case .helloErr(let body):
            fail(
                .localClose,
                body.code == .versionMismatch ? .versionMismatch : .helloRejected(body.code.rawValue))
        default:
            fail(.localClose, .unexpectedFirstMessage)
        }
    }

    // MARK: - Session (on queue)

    func handle(line: Data) {
        switch state {
        case .handshaking: handleFirst(line)
        case .connected: handleSessionLine(line)
        case .idle, .closed: return
        }
    }

    private func handleSessionLine(_ line: Data) {
        guard let message = try? HCMessage.decode(line: line), Self.brainToClient.contains(message.type)
        else {
            badLines += 1  // dropped and counted; nothing from the line is kept or logged
            if badLines >= Self.maxBadLines { fail(.badLines, .closed) }
            return
        }
        badLines = 0
        if message.type == .heartbeat { lastPeerBeat = options.clock.now }  // before the callback queue
        guard inFlight < Self.maxInFlightCallbacks else { return fail(.backlog, .closed) }
        inFlight += 1
        let onMessage = options.onMessage
        options.callbackQueue.async { [weak self] in
            onMessage(message)
            guard let self else { return }
            self.queue.async { self.inFlight -= 1 }
        }
    }

    private func startHeartbeat() {
        let clock = options.clock
        let interval = options.heartbeatInterval
        let start = clock.now
        timers.append(
            Task { [weak self] in
                var next = start + interval
                while !Task.isCancelled {
                    await clock.sleep(until: next)
                    guard !Task.isCancelled, let self else { return }
                    self.queue.async { self.heartbeatTick() }
                    next += interval
                }
            })
    }

    private func heartbeatTick() {
        guard case .connected = state else { return }
        let message = HCMessage.heartbeat(tsNs: Self.timestamp(), seq: heartbeatSeq, tap: options.tap())
        heartbeatSeq += 1
        guard let data = try? message.encodeCanonical() else { return }
        _ = enqueue(data)
    }

    private func cancelTimers() {
        for timer in timers { timer.cancel() }
        timers.removeAll()
    }

    /// Ends the bridge once. During the handshake `start()` throws `handshakeError`; once established,
    /// `onPeerLost(reason)` fires on the callback queue.
    func fail(_ reason: PeerLostReason, _ handshakeError: BridgeError) {
        let previous = state
        if case .closed = previous { return }
        state = .closed
        ticket = nil
        cancelTimers()
        releaseIO()
        switch previous {
        case .handshaking(let continuation):
            continuation.resume(returning: .failure(handshakeError))
        case .connected:
            let onPeerLost = options.onPeerLost
            options.callbackQueue.async { onPeerLost(reason) }
        case .idle, .closed:
            break
        }
    }

    /// Cancels the sources (the last cancel handler closes the fd) or closes the fd directly.
    private func releaseIO() {
        output = []
        outputOffset = 0
        framer = LineFramer()
        guard !fdReleased else { return }
        fdReleased = true
        guard let readSource, let writeSource else {
            Darwin.close(fd)
            return
        }
        if writeSuspended {
            writeSuspended = false
            writeSource.resume()  // a suspended source never runs its cancel handler
        }
        readSource.cancel()
        writeSource.cancel()
    }

    static func timestamp() -> Int64 {
        Int64(clamping: DispatchTime.now().uptimeNanoseconds)
    }

    // Test hooks.
    var pendingOutputBytes: Int { queue.sync { output.count - outputOffset } }
}
