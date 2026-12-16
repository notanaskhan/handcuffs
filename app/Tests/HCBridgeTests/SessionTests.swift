import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

@Suite struct HeartbeatTests {
    @Test func noneBeforeHelloOkThenExactlyOnePerTick() async throws {
        let (fd, peer) = makeSocketPair()
        let clock = FakeClock()
        let bridge = Bridge(connectedFD: fd, options: Recorder().options(clock: clock))
        async let started: Void = bridge.start()
        #expect(try await peer.readMessage()?.type == .hello)
        try await clock.waitForSleepers(1)  // the hello timeout only
        clock.advance(by: .milliseconds(1500))
        #expect(await peer.readLine(timeout: 0.1) == .timeout)
        peer.write(Fixture.helloOk())
        try await started

        for seq in Int64(0)..<4 {
            try await clock.waitForSleepers(1)
            clock.advance(by: .milliseconds(500))
            let beat = try #require(try await peer.readMessage())
            #expect(beat.body == .heartbeat(HeartbeatBody(seq: seq, tap: .absent)))
            #expect(beat.agent == "agt_session")
            #expect(await peer.readLine(timeout: 0.05) == .timeout)
        }
        bridge.close()
        clock.advance(by: .seconds(2))
        #expect(await peer.readLine(timeout: 0.2) == .eof)  // no heartbeat after close
    }

    @Test func tapValueComesFromTheProvider() async throws {
        let (fd, peer) = makeSocketPair()
        let clock = FakeClock()
        var options = Recorder().options(clock: clock)
        options.tap = { .ok }
        let bridge = Bridge(connectedFD: fd, options: options)
        async let started: Void = bridge.start()
        _ = await peer.readLine()
        peer.write(Fixture.helloOk())
        try await started
        try await clock.waitForSleepers(1)
        clock.advance(by: .milliseconds(500))
        #expect(try await peer.readMessage()?.body == .heartbeat(HeartbeatBody(seq: 0, tap: .ok)))
        bridge.close()
    }
}

@Suite struct DirectionTests {
    @Test func brainTypesAreDeliveredOnTheCallbackQueue() async throws {
        let session = try await Session.connected()
        for name in ["act--press", "stopped", "heartbeat--brain", "observe"] {
            session.peer.write(Fixture.line(name))
        }
        try await eventually { session.recorder.received.count == 4 }
        #expect(session.recorder.received.map(\.type) == [.act, .stopped, .heartbeat, .observe])
        session.bridge.close()
    }

    @Test func clientTypesAndLateHelloOkAreDroppedAndKeepTheKey() async throws {
        let session = try await Session.connected()
        session.peer.write(Fixture.line("hello"))
        session.peer.write(Fixture.helloOk(key: Fixture.otherKey))
        session.peer.write(Fixture.helloErr("bad_token"))
        session.peer.write(Fixture.line("transcript"))
        session.peer.write(Fixture.line("stopped"))
        try await eventually { session.recorder.received.count == 1 }
        #expect(session.recorder.received.map(\.type) == [.stopped])
        #expect(session.bridge.ticketKey()?.withValue { $0 } == Fixture.key)
        session.bridge.close()
    }

    @Test func fifteenBadLinesThenAGoodOneKeepItUp() async throws {
        let session = try await Session.connected()
        let bad = ["\n", "nope\n", "{}\n", Fixture.line("hello")]
        for index in 0..<15 { session.peer.write(bad[index % bad.count]) }
        session.peer.write(Fixture.line("stopped"))
        for index in 0..<15 { session.peer.write(bad[index % bad.count]) }
        session.peer.write(Fixture.line("stopped"))
        try await eventually { session.recorder.received.count == 2 }
        #expect(session.recorder.lost.isEmpty)
        for _ in 0..<16 { session.peer.write("\n") }
        try await session.recorder.expectLostOnce(.badLines)
        #expect(session.bridge.ticketKey() == nil)
    }

    @Test func sendRefusesBrainTypes() async throws {
        let session = try await Session.connected()
        let act = try HCMessage.decode(line: Data(Fixture.line("act--press").utf8))
        #expect(throws: BridgeError.wrongDirection) { try session.bridge.send(act) }
        session.bridge.close()
    }
}

@Suite struct LifecycleTests {
    @Test func eofFiresPeerLostOnceAndClearsTheKey() async throws {
        let session = try await Session.connected()
        session.peer.close()
        try await session.recorder.expectLostOnce(.eof)
        #expect(session.bridge.ticketKey() == nil)
        session.bridge.close()  // no second callback
        try await session.recorder.expectLostOnce(.eof)
        #expect(throws: BridgeError.closed) { try session.bridge.send(.heartbeat(tsNs: 1, seq: 0, tap: nil)) }
    }

    @Test func localCloseFiresOnce() async throws {
        let session = try await Session.connected()
        session.bridge.close()
        session.bridge.close()
        try await session.recorder.expectLostOnce(.localClose)
        #expect(await session.peer.readLine(timeout: 1) == .eof)
        await #expect(throws: BridgeError.closed) { try await session.bridge.start() }  // single-use
    }

    @Test func partialLineAtEOFIsAFramingLoss() async throws {
        let session = try await Session.connected()
        session.peer.write("{\"v\":1")
        session.peer.close()
        try await session.recorder.expectLostOnce(.framing)
    }

    @Test func oversizeLineIsAFramingLoss() async throws {
        let session = try await Session.connected()
        let writer = session.peer
        Thread.detachNewThread { writer.write(Data(repeating: 0x61, count: 4 * 1024 * 1024 + 1)) }
        try await session.recorder.expectLostOnce(.framing)
    }

    @Test func writeToAClosedPeerErrorsAndFiresPeerLost() async throws {
        let session = try await Session.connected()
        session.peer.close()  // the write fails with EPIPE (no SIGPIPE), or EOF closes the session first
        var failure: BridgeError?
        for seq in Int64(0)..<100 where failure == nil {
            do throws(BridgeError) {
                try session.bridge.send(.heartbeat(tsNs: 1, seq: seq, tap: .absent))
            } catch {
                failure = error
            }
        }
        #expect(failure != nil)
        try await eventually { !session.recorder.lost.isEmpty }
        try await Task.sleep(for: .milliseconds(50))
        #expect(session.recorder.lost.count == 1)
    }
}
