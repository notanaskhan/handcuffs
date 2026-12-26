import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

@Suite struct HandshakeTests {
    /// Starts a bridge on a socketpair and returns the pieces; `start()` runs in a child task.
    private func begin(expectedPID: pid_t = getpid(), clock: FakeClock = FakeClock()) -> (
        Bridge, PeerEnd, Task<BridgeError?, Never>
    ) {
        let (fd, peer) = makeSocketPair()
        let bridge = Bridge(
            connectedFD: fd, options: Recorder().options(clock: clock, expectedPID: expectedPID))
        let task = Task { () -> BridgeError? in
            do throws(BridgeError) {
                try await bridge.start()
                return nil
            } catch {
                return error
            }
        }
        return (bridge, peer, task)
    }

    @Test func wrongPeerPIDFailsAndWritesNothing() async throws {
        let (_, peer, task) = begin(expectedPID: getpid() + 1)
        #expect(await task.value == .peerNotParent)
        #expect(await peer.readLine(timeout: 0.2) == .eof)  // closed without a single byte
    }

    @Test func firstLineIsACanonicalHelloWithTheToken() async throws {
        let (bridge, peer, task) = begin()
        guard case .line(let line) = await peer.readLine() else { throw TestTimeout() }
        let hello = try HCMessage.decode(line: line)
        #expect(try hello.encodeCanonical() == line)
        guard case .hello(let body) = hello.body else { throw TestTimeout() }
        #expect(body.token == Fixture.tokenValue)
        #expect(body.minor == ProtocolVersion.minor && ProtocolVersion.minor == 31)
        #expect(body.capabilities.isEmpty)
        #expect(body.permissions.accessibility == .notDetermined)
        #expect(hello.agent == "agt_session")
        peer.write(Fixture.helloOk())
        #expect(await task.value == nil)
        #expect(bridge.ticketKey()?.withValue { $0 } == Fixture.key)
    }

    @Test func helloErrBadTokenIsRejected() async throws {
        let (bridge, peer, task) = begin()
        _ = await peer.readLine()
        peer.write(Fixture.helloErr("bad_token"))
        #expect(await task.value == .helloRejected("bad_token"))
        #expect(bridge.ticketKey() == nil)
    }

    @Test func helloErrVersionMismatch() async throws {
        let (_, peer, task) = begin()
        _ = await peer.readLine()
        peer.write(Fixture.helloErr("version_mismatch"))
        #expect(await task.value == .versionMismatch)
    }

    @Test func noReplyWithinTwoSecondsOfFakeTimeTimesOut() async throws {
        let clock = FakeClock()
        let (_, peer, task) = begin(clock: clock)
        _ = await peer.readLine()
        try await clock.waitForSleepers(1)
        clock.advance(by: .milliseconds(1999))
        try await Task.sleep(for: .milliseconds(30))
        clock.advance(by: .milliseconds(1))
        #expect(await task.value == .helloTimeout)
    }

    @Test func heartbeatBeforeHelloOkIsFatal() async throws {
        let (_, peer, task) = begin()
        _ = await peer.readLine()
        peer.write(Fixture.line("heartbeat--brain"))
        #expect(await task.value == .unexpectedFirstMessage)
    }

    @Test func malformedFirstLineIsFatal() async throws {
        let (_, peer, task) = begin()
        _ = await peer.readLine()
        peer.write("not json\n")
        #expect(await task.value == .malformedReply)
    }

    @Test func eofBeforeAnyReplyIsClosedBeforeHello() async throws {
        let (_, peer, task) = begin()
        _ = await peer.readLine()
        peer.close()
        #expect(await task.value == .closedBeforeHello)
    }

    @Test func peerGoneBeforeStartIsClosedBeforeHelloAndRetryable() async throws {
        let (fd, peer) = makeSocketPair()
        try UnixSocket.configure(fd, nonBlocking: false)  // as Connector does before connect
        peer.close()
        let bridge = Bridge(connectedFD: fd, options: Recorder().options(clock: FakeClock()))
        await #expect(throws: BridgeError.closedBeforeHello) { try await bridge.start() }
        #expect(Connector.isRetryable(.closedBeforeHello))
        #expect(!Connector.isRetryable(.peerNotParent))
        #expect(!Connector.isRetryable(.helloTimeout))
        #expect(!Connector.isRetryable(.malformedReply))
    }

    @Test func sendRefusedBeforeHelloOkAndStartIsSingleUse() async throws {
        let (bridge, peer, task) = begin()
        _ = await peer.readLine()
        #expect(throws: BridgeError.notConnected) {
            try bridge.send(.heartbeat(tsNs: 1, seq: 0, tap: .absent))
        }
        peer.write(Fixture.helloOk())
        #expect(await task.value == nil)
        await #expect(throws: BridgeError.closed) { try await bridge.start() }
    }

    @Test func helloOkFollowedByMessagesInTheSameRead() async throws {
        let (fd, peer) = makeSocketPair()
        let recorder = Recorder()
        let bridge = Bridge(connectedFD: fd, options: recorder.options(clock: FakeClock()))
        async let started: Void = bridge.start()
        _ = await peer.readLine()
        peer.write(Fixture.helloOk() + Fixture.line("act--press"))
        try await started
        try await eventually { recorder.received.count == 1 }
        #expect(recorder.received.first?.type == .act)
    }
}

/// Connector → PeerCheck → Bridge against a real AF_UNIX listener. Real time slowed 4× by
/// `ScaledBridgeClock`, so the product deadlines survive a heavily loaded machine.
@Suite struct ListenerTests {
    @Test func fullPathConnectsThroughARealListener() async throws {
        let listener = try FakeListener { _, peer in
            guard (try? peer.readMessageSync())?.type == .hello else { return }
            peer.write(Fixture.helloOk())
            peer.drainUntilClosed()
        }
        let recorder = Recorder()
        let bridge = try await Bridge.open(
            path: listener.path, options: recorder.options(clock: ScaledBridgeClock()))
        #expect(bridge.ticketKey()?.withValue { $0 } == Fixture.key)
        bridge.close()
        try await recorder.expectLostOnce(.localClose)
    }

    @Test func busySlotIsRetriedUntilTheThirdConnection() async throws {
        let listener = try FakeListener { index, peer in
            guard index >= 2 else { return peer.close() }  // closed silently, no reply
            guard (try? peer.readMessageSync())?.type == .hello else { return }
            peer.write(Fixture.helloOk())
            peer.drainUntilClosed()
        }
        let bridge = try await Bridge.open(
            path: listener.path, options: Recorder().options(clock: ScaledBridgeClock()))
        #expect(listener.connections == 3)
        #expect(bridge.ticketKey() != nil)
        bridge.close()
    }

    @Test func wrongPeerIsFatalOnTheConnectorPathAndSendsNothing() async throws {
        let received = ReceivedBytes()
        let listener = try FakeListener { _, peer in received.record(peer.readLineSync(timeout: 10)) }
        let options = Recorder().options(clock: ScaledBridgeClock(), expectedPID: getpid() + 1)
        await #expect(throws: BridgeError.peerNotParent) {
            try await Bridge.open(path: listener.path, options: options)
        }
        try await eventually(10) { received.result != nil }
        #expect(received.result == .eof)
        #expect(listener.connections == 1)
    }

    @Test(arguments: ["not json\n", Fixture.helloErr("bad_token")])
    func badReplyIsNeverRetried(reply: String) async throws {
        let listener = try FakeListener { _, peer in
            _ = peer.readLineSync()
            peer.write(reply)
            _ = peer.readLineSync(timeout: 1)
        }
        let options = Recorder().options(clock: ScaledBridgeClock())
        await #expect(throws: BridgeError.self) {
            try await Bridge.open(path: listener.path, options: options)
        }
        try await Task.sleep(for: .milliseconds(150))
        #expect(listener.connections == 1)
    }
}

final class ReceivedBytes: @unchecked Sendable {
    private let lock = NSLock()
    private var value: PeerEnd.ReadResult?

    var result: PeerEnd.ReadResult? { lock.withLock { value } }

    func record(_ result: PeerEnd.ReadResult) {
        lock.withLock { value = result }
    }
}
