import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

/// Security review fixes: parent binding in the peer check, and callback back-pressure.
@Suite struct PeerParentTests {
    private func start(_ options: BridgeOptions) async -> (BridgeError?, PeerEnd) {
        let (fd, peer) = makeSocketPair()
        let bridge = Bridge(connectedFD: fd, options: options)
        do throws(BridgeError) {
            try await bridge.start()
            return (nil, peer)
        } catch {
            return (error, peer)
        }
    }

    @Test(arguments: [pid_t(1), 0, -1])
    func expectedPIDOfLaunchdOrLessIsRejected(pid: pid_t) async throws {
        let (error, peer) = await start(Recorder().options(clock: FakeClock(), expectedPID: pid))
        #expect(error == .parentGone)
        #expect(await peer.readLine(timeout: 0.2) == .eof)  // nothing written
    }

    @Test func parentChangedSinceLaunchIsRejected() async throws {
        // The socket peer matches expectedPID, but our parent is now someone else (orphaned → launchd).
        let options = Recorder().options(clock: FakeClock(), expectedPID: getpid(), parentPID: 1)
        let (error, peer) = await start(options)
        #expect(error == .parentGone)
        #expect(await peer.readLine(timeout: 0.2) == .eof)
    }

    @Test func parentGoneIsNeverRetried() {
        #expect(!Connector.isRetryable(.parentGone))
    }

    @Test func parentGoneOnTheConnectorPathFailsFast() async throws {
        let listener = try FakeListener { _, peer in _ = peer.readLineSync(timeout: 1) }
        let clock = FakeClock(autoAdvance: true)
        let options = Recorder().options(clock: clock, expectedPID: getpid(), parentPID: 1)
        await #expect(throws: BridgeError.parentGone) {
            try await Bridge.open(path: listener.path, options: options)
        }
        #expect(clock.recordedSleeps.isEmpty)
    }

    @Test func productionDefaultIsGetppid() {
        let options = BridgeOptions(
            expectedPID: 42, token: Fixture.token, clock: FakeClock(), callbackQueue: .main,
            onMessage: { _ in }, onPeerLost: { _ in })
        #expect(options.parentPID() == getppid())
    }
}

@Suite struct BacklogTests {
    @Test func slowConsumerClosesTheSessionWithBacklog() async throws {
        let (fd, peer) = makeSocketPair()
        let recorder = Recorder()
        let gate = DispatchSemaphore(value: 0)
        let delivered = ReceivedLines()
        var options = recorder.options(clock: FakeClock())
        options.onMessage = { _ in
            delivered.add()
            gate.wait()  // a consumer that never keeps up
        }
        let bridge = Bridge(connectedFD: fd, options: options)
        async let started: Void = bridge.start()
        _ = await peer.readLine()
        peer.write(Fixture.helloOk())
        try await started

        let line = Fixture.line("stopped")
        let writer = peer
        Thread.detachNewThread {
            writer.write(String(repeating: line, count: Bridge.maxInFlightCallbacks + 50))
        }
        try await eventually { bridge.ticketKey() == nil }  // closed while the consumer is stuck
        for _ in 0..<(Bridge.maxInFlightCallbacks + 50) { gate.signal() }
        try await recorder.expectLostOnce(.backlog)
        #expect(delivered.count <= Bridge.maxInFlightCallbacks)
    }

    @Test func aConsumerThatKeepsUpIsFine() async throws {
        let session = try await Session.connected()
        let line = Fixture.line("stopped")
        let batch = Bridge.maxInFlightCallbacks / 2
        for round in 1...4 {
            session.peer.write(String(repeating: line, count: batch))
            try await eventually { session.recorder.received.count == batch * round }
        }
        #expect(session.recorder.lost.isEmpty)
        session.bridge.close()
    }
}
