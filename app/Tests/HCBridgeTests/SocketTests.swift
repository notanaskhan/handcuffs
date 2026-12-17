import Darwin
import Foundation
import HCProtocol
import Synchronization
import Testing

@testable import HCBridge

/// A real AF_UNIX listener in a short temp dir. Each accepted connection is handed to `script` on a
/// background thread, with its index. That thread owns the listening fd and closes it (and removes the
/// socket and dir) when it exits; deinit only asks it to stop, so no fd number is ever used after close.
final class FakeListener: Sendable {
    let directory: String
    let path: String
    private let accepted = ReceivedLines()
    private let stop = StopFlag()

    var connections: Int { accepted.count }

    init(script: @escaping @Sendable (Int, PeerEnd) -> Void) throws {
        var template = Array("/tmp/hcb.XXXXXX".utf8CString)
        guard let made = mkdtemp(&template) else { throw TestTimeout() }
        directory = String(cString: made)
        path = directory + "/brain.sock"
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { throw TestTimeout() }
        var address = try UnixSocket.address(path)
        let bound = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard bound == 0, listen(fd, 8) == 0 else {
            Darwin.close(fd)
            throw TestTimeout()
        }
        let (counter, stop, path, directory) = (accepted, stop, path, directory)
        Thread.detachNewThread {
            defer {
                Darwin.close(fd)
                unlink(path)
                rmdir(directory)
            }
            while !stop.isSet {
                var poller = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
                guard poll(&poller, 1, 20) > 0 else { continue }
                let client = accept(fd, nil, nil)
                guard client >= 0 else { continue }
                let index = counter.count
                counter.add()
                script(index, PeerEnd(fd: client))
            }
        }
    }

    deinit {
        stop.set()
    }
}

final class StopFlag: Sendable {
    private let flag = Mutex(false)

    var isSet: Bool { flag.withLock { $0 } }

    func set() {
        flag.withLock { $0 = true }
    }
}

@Suite struct SocketTests {
    @Test func peerPIDOnASocketPairIsOurOwnPID() throws {
        let (fd, peer) = makeSocketPair()
        defer { Darwin.close(fd) }
        #expect(try UnixSocket.peerPID(fd).get() == getpid())
        #expect(try UnixSocket.peerPID(peer.fd).get() == getpid())
    }

    @Test func bridgeSetsCloexecNoSigpipeAndNonBlocking() throws {
        let (fd, peer) = makeSocketPair()
        _ = peer
        let bridge = Bridge(connectedFD: fd, options: Recorder().options(clock: FakeClock()))
        #expect(fcntl(fd, F_GETFD) & FD_CLOEXEC != 0)
        #expect(fcntl(fd, F_GETFL) & O_NONBLOCK != 0)
        var value: Int32 = 0
        var length = socklen_t(MemoryLayout<Int32>.size)
        #expect(getsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &value, &length) == 0)
        #expect(value != 0)
        bridge.close()
    }

    @Test func connectorSocketsGetCloexecAndNoSigpipe() throws {
        let listener = try FakeListener { _, peer in _ = peer.readLineSync(timeout: 1) }
        let fd = try UnixSocket.connect(path: listener.path)
        defer { Darwin.close(fd) }
        #expect(fcntl(fd, F_GETFD) & FD_CLOEXEC != 0)
        var value: Int32 = 0
        var length = socklen_t(MemoryLayout<Int32>.size)
        #expect(getsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &value, &length) == 0)
        #expect(value != 0)
    }

    @Test func writeToAClosedPeerReturnsEPIPEInsteadOfSignalling() throws {
        let (fd, peer) = makeSocketPair()
        defer { Darwin.close(fd) }
        try UnixSocket.configure(fd, nonBlocking: true)
        let (written, code) = spawnGate.withLock { _ in
            peer.close()
            let byte: [UInt8] = [0x0A]
            let written = Darwin.write(fd, byte, 1)
            return (written, errno)
        }
        #expect(written == -1)
        #expect(code == EPIPE)
    }

    @Test func socketPathOf104BytesIsRefusedNotTruncated() throws {
        let long = "/tmp/" + String(repeating: "x", count: 99)  // 104 bytes
        #expect(long.utf8.count == 104)
        #expect(throws: BridgeError.socketPathTooLong) { try UnixSocket.connect(path: long) }
        #expect(throws: BridgeError.socketPathTooLong) { try UnixSocket.address("") }
        #expect(throws: BridgeError.socketPathTooLong) { try UnixSocket.address("/tmp/a\0b") }
        // 103 bytes fits, so the failure is the missing file instead.
        #expect(throws: BridgeError.connectFailed(errno: ENOENT)) {
            try UnixSocket.connect(path: String(long.dropLast()))
        }
    }

    @Test func openRefusesALongPathWithoutRetrying() async throws {
        let clock = FakeClock(autoAdvance: true)
        let options = Recorder().options(clock: clock)
        await #expect(throws: BridgeError.socketPathTooLong) {
            try await Bridge.open(path: "/tmp/" + String(repeating: "y", count: 200), options: options)
        }
        #expect(clock.recordedSleeps.isEmpty)
    }

    @Test func socketPathDefaultAndOverride() {
        #expect(
            SocketPath.resolve(environment: [:], home: "/Users/me")
                == "/Users/me/Library/Application Support/handcuffs/run/brain.sock")
        #expect(
            SocketPath.resolve(environment: ["HC_SOCKET": "/tmp/x.sock"], home: "/Users/me") == "/tmp/x.sock")
    }

    @Test func connectorBacksOffUntilTheDeadline() async throws {
        let clock = FakeClock(autoAdvance: true)
        let options = Recorder().options(clock: clock)
        await #expect(throws: BridgeError.connectTimeout) {
            try await Bridge.open(path: "/tmp/hcb-does-not-exist/brain.sock", options: options)
        }
        let expected: [Duration] =
            [
                .milliseconds(50), .milliseconds(100), .milliseconds(200), .milliseconds(400),
                .milliseconds(800),
            ]
            + Array(repeating: .seconds(1), count: 8) + [.milliseconds(450)]
        #expect(clock.recordedSleeps == expected)
        #expect(clock.now == .seconds(10))
    }
}
