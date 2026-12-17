import Darwin
import Dispatch
import Foundation
import HCBridge
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

/// F033 test support: an ordered recorder, a temp run dir, a fake-sink ledger behind a `SessionGuard`, and a
/// real `Bridge` over a socketpair. No CGEvent, no TCC, no real signal, no real exit.

/// One ordered log shared by the sink, the journal, `log`, `tell`, `close` and `exit`.
final class Ledgerbook: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String] = []

    func add(_ item: String) { lock.withLock { items.append(item) } }

    var values: [String] { lock.withLock { items } }
    func count(_ prefix: String) -> Int { values.filter { $0.hasPrefix(prefix) }.count }
}

let testAgent = "agt_cli"

/// "cmd↑ latched" style names for the sink's posts.
func describeUp(_ event: InputEvent) -> String {
    let what: String
    switch event.input {
    case .key(let code): what = "k\(code)"
    case .modifier(let modifier): what = "\(modifier)"
    case .button: what = "button"
    }
    return "\(event.down ? "down" : "up") \(what) \(event.pid)"
}

/// A temp dir that is ours and 0700, removed at deinit.
final class TempDir: @unchecked Sendable {
    let path: String

    init() {
        var template = Array("/tmp/hcf33.XXXXXX".utf8CString)
        path = String(cString: mkdtemp(&template)!)
        chmod(path, 0o700)
    }

    deinit {
        try? FileManager.default.removeItem(atPath: path)
    }

    func file(_ name: String) -> String { path + "/" + name }
    var names: [String] { ((try? FileManager.default.contentsOfDirectory(atPath: path)) ?? []).sorted() }
    func exists(_ name: String) -> Bool { FileManager.default.fileExists(atPath: file(name)) }
}

/// A `SessionGuard` over a fake-sink ledger, journaled to a temp held-input file, with fake exit/close.
final class GuardRig: @unchecked Sendable {
    let book = Ledgerbook()
    let latch = StopLatch()
    let sink: FakeEventSink
    let dir = TempDir()
    let store: HeldInputStore
    let ledger: HeldLedger
    let guardian: SessionGuard
    let exited = DispatchSemaphore(value: 0)
    /// Keeps the test's bridge alive for the whole test (a released Bridge closes without `onPeerLost`).
    var bridge: Bridge?
    static let writer = HeldInputContents.Writer(pid: 777, startMs: 1_000)
    static let fileName = HeldInputStore.name(writer: writer)

    init() {
        let (book, latch) = (book, latch)
        sink = FakeEventSink(onPost: { event in
            book.add("\(describeUp(event)) latched=\(latch.isStopped)")
        })
        store = HeldInputStore(directory: dir.path)
        let journal = HeldInputJournal(
            store: store, writer: Self.writer, isLive: { true },
            identity: { _ in AppIdentity(bundle: "com.example.Sample", launchMs: 5) })
        ledger = StopRelease.ledger(
            sink: sink, latch: latch, processStart: FakeProcessStarts.alwaysRunning, journal: journal)
        let exited = exited
        guardian = SessionGuard(
            latch: latch, ledger: ledger, log: { book.add("log \($0)") },
            tell: { book.add("tell \($0.rawValue)") },
            exit: { code in
                book.add("exit \(code)")
                exited.signal()
            },
            pause: { book.add("pause \($0)") })
        guardian.attach(close: { book.add("close") })
    }

    /// cmd↓ then shift↓ on pid 4242.
    func holdCmdShift() {
        #expect(ledger.down(.modifier(.command), pid: 4242, agent: testAgent) == .posted)
        #expect(ledger.down(.modifier(.shift), pid: 4242, agent: testAgent) == .posted)
    }

    func waitForExit() -> Bool { exited.wait(timeout: .now() + 5) == .success }

    /// The book after the two downs.
    var afterDowns: [String] { Array(book.values.drop(while: { $0.hasPrefix("down") })) }
}

// MARK: - A real bridge on a socketpair

/// The test's end of a socket: raw writes, line reads with a timeout.
final class TestPeer: @unchecked Sendable {
    let fd: Int32
    private var pending: [UInt8] = []
    private let lock = NSLock()
    private var closed = false

    init(fd: Int32) {
        self.fd = fd
        _ = fcntl(fd, F_SETNOSIGPIPE, 1)
    }

    deinit { close() }

    func close() {
        let first = lock.withLock {
            defer { closed = true }
            return !closed
        }
        if first { Darwin.close(fd) }
    }

    func write(_ text: String) {
        let bytes = Array(text.utf8)
        var offset = 0
        while offset < bytes.count {
            let written = bytes.withUnsafeBytes {
                Darwin.write(fd, $0.baseAddress! + offset, $0.count - offset)
            }
            if written <= 0 { return }
            offset += written
        }
    }

    enum Line: Equatable {
        case message(HCMessageType)
        case eof
        case timeout
    }

    /// The next line's type, EOF or a timeout. Blocking.
    func next(timeout: Double = 3) -> Line {
        let end = Date().addingTimeInterval(timeout)
        while true {
            if let newline = pending.firstIndex(of: 0x0A) {
                let line = Data(pending[...newline])
                pending.removeFirst(newline + 1)
                guard let message = try? HCMessage.decode(line: line) else { return .timeout }
                return .message(message.type)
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

    /// Every line type until EOF (or the timeout).
    func untilClosed(timeout: Double = 5) -> [HCMessageType]? {
        var types: [HCMessageType] = []
        let end = Date().addingTimeInterval(timeout)
        while true {
            switch next(timeout: max(0.01, end.timeIntervalSinceNow)) {
            case .message(let type): types.append(type)
            case .eof: return types
            case .timeout: return nil
            }
        }
    }
}

enum WireFixture {
    static let repo = ClientPaths.app.deletingLastPathComponent()

    static func line(_ name: String) -> String {
        let url = repo.appendingPathComponent("protocol/fixtures/valid/\(name).json")
        let text = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
        return text.trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
    }

    static func message(_ name: String) throws -> HCMessage {
        try HCMessage.decode(line: Data(line(name).utf8))
    }

    static let token = try! SessionToken(validating: String(repeating: "ab", count: 32))
}

/// A bounded synchronous wait (callable from async tests).
func waitFor(_ semaphore: DispatchSemaphore, seconds: Double = 5) {
    _ = semaphore.wait(timeout: .now() + seconds)
}

/// A `Bridge` past `hello_ok` whose callbacks go through `rig.guardian`, as in `ClientApp`.
func connectedBridge(
    _ rig: GuardRig, peerTimeout: Duration = .seconds(3600),
    handler: @escaping @Sendable (HCMessage) throws -> Void = { _ in }
) async throws -> (Bridge, TestPeer) {
    var fds: [Int32] = [0, 0]
    precondition(socketpair(AF_UNIX, SOCK_STREAM, 0, &fds) == 0)
    let peer = TestPeer(fd: fds[1])
    var options = BridgeOptions(
        expectedPID: getpid(), token: WireFixture.token, clock: ContinuousBridgeClock(),
        callbackQueue: DispatchQueue(label: HCBridge.HCClient.callbackQueueLabel),
        onMessage: rig.guardian.dispatch(handler), onPeerLost: { rig.guardian.peerLost($0) })
    options.parentPID = { getpid() }
    options.peerTimeout = peerTimeout
    options.helloTimeout = .seconds(30)  // a loaded machine must not fail the handshake (real clock)
    let bridge = Bridge(connectedFD: fds[0], options: options)
    let hello = DispatchSemaphore(value: 0)
    Thread.detachNewThread {  // its own thread: the GCD pool may be saturated by other tests
        if peer.next() == .message(.hello) { peer.write(WireFixture.line("hello_ok")) }
        hello.signal()
    }
    try await bridge.start()
    waitFor(hello)
    rig.bridge = bridge
    rig.guardian.attach(close: { [weak bridge] in
        rig.book.add("close")
        bridge?.close()
    })
    return (bridge, peer)
}
