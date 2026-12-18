import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

/// F033 contract Rev 3 item 9: one real `hc-client` process ends on SIGTERM through its dispatch signal
/// source: it sends `stop{source: signal}`, closes the socket and exits 143.
///
/// Nothing can be posted: HOME and the run dir are a fresh temp dir with no held-input file (asserted
/// before the spawn), so the replay finds nothing and the ledger stays empty. No record is written.
@Suite(.serialized) struct ClientProcessTests {
    /// What the fake brain saw, written on its accept thread.
    final class Seen: @unchecked Sendable {
        private let lock = NSLock()
        private var types: [HCMessageType] = []
        private var stopSource: StopSource?
        private var closed = false
        let firstBeat = DispatchSemaphore(value: 0)
        let done = DispatchSemaphore(value: 0)

        func add(_ message: HCMessage) {
            lock.withLock {
                types.append(message.type)
                if case .stop(let body) = message.body { stopSource = body.source }
            }
            if message.type == .heartbeat { firstBeat.signal() }
        }

        func finish() {
            lock.withLock { closed = true }
            done.signal()
        }

        var snapshot: (types: [HCMessageType], source: StopSource?, closed: Bool) {
            lock.withLock { (types, stopSource, closed) }
        }
    }

    @Test func sigtermSendsStopClosesAndExits143() throws {
        let seen = Seen()
        let beating = StopFlag()
        let listener = try FakeListener { _, peer in
            guard (try? peer.readMessageSync(timeout: 10))?.type == .hello else { return seen.finish() }
            peer.write(Fixture.helloOk())
            let beatLine = Fixture.line("heartbeat--brain")
            Thread.detachNewThread {  // the brain beats every 50 ms from its own thread
                while !beating.isSet {
                    peer.write(beatLine)
                    usleep(50_000)
                }
            }
            while case .line(let line) = peer.readLineSync(timeout: 10) {
                if let message = try? HCMessage.decode(line: line) { seen.add(message) }
            }
            seen.finish()
        }
        defer { beating.set() }
        let names = try FileManager.default.contentsOfDirectory(atPath: listener.directory)
        #expect(names == ["brain.sock"])  // no held-input file: nothing can be released or posted

        let child = try Self.spawnClient(socket: listener.path, home: listener.directory)
        #expect(seen.firstBeat.wait(timeout: .now() + 10) == .success)  // signals and guard are installed
        #expect(kill(child, SIGTERM) == 0)
        let status = Self.wait(child, seconds: 10)
        #expect(seen.done.wait(timeout: .now() + 10) == .success)
        beating.set()

        #expect(status == 143)
        let (types, source, closed) = seen.snapshot
        #expect(types.contains(.stop))
        #expect(source == .signal)
        #expect(types.filter { $0 == .stop }.count == 1)
        #expect(closed)
        let after = try FileManager.default.contentsOfDirectory(atPath: listener.directory)
        #expect(!after.contains("Library"))  // no event log record (no replay happened)
        #expect(!after.contains { $0.hasPrefix("held-input") })
    }

    /// Spawns hc-client with the token on an inherited pipe, the socket and HOME, nothing else.
    static func spawnClient(socket: String, home: String) throws -> pid_t {
        var fds: [Int32] = [0, 0]
        precondition(pipe(&fds) == 0)
        let token = Array((Fixture.tokenValue + "\n").utf8)
        _ = token.withUnsafeBytes { Darwin.write(fds[1], $0.baseAddress, $0.count) }
        Darwin.close(fds[1])
        defer { Darwin.close(fds[0]) }
        let path = try SessionTokenTests.clientBinary().path
        // F035: HC_STOP_TAP=off, so this real client never creates a real tap (fails closed: tap absent).
        let environment = [
            "HC_SESSION_TOKEN_FD=\(fds[0])", "HC_SOCKET=\(socket)", "HOME=\(home)", "HC_STOP_TAP=off",
            "HC_OVERLAY=off",
        ]
        var argv: [UnsafeMutablePointer<CChar>?] = [strdup(path), nil]
        var envp: [UnsafeMutablePointer<CChar>?] = environment.map { strdup($0) } + [nil]
        defer {
            for pointer in argv + envp { free(pointer) }
        }
        var actions: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&actions)
        defer { posix_spawn_file_actions_destroy(&actions) }
        posix_spawn_file_actions_addopen(&actions, 1, "/dev/null", O_WRONLY, 0)
        // Only stdin, stderr and the token pipe are inherited. Without CLOEXEC_DEFAULT the child also
        // inherits every socketpair end that tests running in parallel hold open, so their "peer closed"
        // never reaches the bridge (LifecycleTests.writeToAClosedPeerErrorsAndFiresPeerLost).
        for inherited in [Int32(0), 2, fds[0]] { posix_spawn_file_actions_addinherit_np(&actions, inherited) }
        var attributes: posix_spawnattr_t?
        posix_spawnattr_init(&attributes)
        defer { posix_spawnattr_destroy(&attributes) }
        posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_CLOEXEC_DEFAULT))
        var pid: pid_t = 0
        let result = spawnGate.withLock { _ in posix_spawn(&pid, path, &actions, &attributes, &argv, &envp) }
        guard result == 0 else { throw TestTimeout() }
        return pid
    }

    /// The exit status, or -1 if it didn't exit within `seconds` (then it is killed).
    static func wait(_ pid: pid_t, seconds: Double) -> Int32 {
        let end = Date().addingTimeInterval(seconds)
        var status: Int32 = 0
        while Date() < end {
            let reaped = waitpid(pid, &status, WNOHANG)
            if reaped == pid {
                return (status & 0x7F) == 0 ? (status >> 8) & 0xFF : -(status & 0x7F)
            }
            usleep(10_000)
        }
        kill(pid, SIGKILL)
        waitpid(pid, &status, 0)
        return -1
    }
}
