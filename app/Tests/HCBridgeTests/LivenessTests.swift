import Darwin
import Dispatch
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

/// F033: two missed brain heartbeats end the session (contract "HCBridge: brain heartbeat watchdog", Rev 3
/// item 2). Fake clock only; the peer is the test's end of a socketpair.
@Suite(.serialized) struct LivenessTests {
    static let beat = Fixture.line("heartbeat--brain")

    /// A connected bridge with the production 1 s `peerTimeout`, the watchdog and heartbeat timers asleep.
    static func session() async throws -> Session {
        let session = try await Session.connected(peerTimeout: .seconds(1))
        try await session.clock.waitForSleepers(2)
        return session
    }

    /// Delivers one brain heartbeat and waits until the bridge queue has decoded it.
    static func beat(_ session: Session) async throws {
        let before = session.recorder.received.count
        session.peer.write(beat)
        try await eventually { session.recorder.received.count > before }
    }

    @Test func productionTimeoutIsTwoHeartbeats() {
        let options = BridgeOptions(
            expectedPID: 1, token: Fixture.token, clock: FakeClock(), callbackQueue: .main,
            onMessage: { _ in }, onPeerLost: { _ in })
        #expect(options.peerTimeout == .seconds(1))
        #expect(options.heartbeatInterval * 2 == options.peerTimeout)
    }

    @Test func silenceAfterTheLastBeatEndsTheSessionAtOneSecond() async throws {
        let session = try await Self.session()
        session.clock.advance(by: .milliseconds(500))
        try await Self.beat(session)
        session.clock.advance(by: .milliseconds(500))
        try await Self.beat(session)  // last beat at 1.0
        session.clock.advance(by: .milliseconds(900))  // 1.9: 0.9 s of silence
        try await Task.sleep(for: .milliseconds(50))
        #expect(session.recorder.lost.isEmpty)
        session.clock.advance(by: .milliseconds(200))  // 2.1: 1.1 s of silence
        try await session.recorder.expectLostOnce(.heartbeatMissed)
        session.peer.drainUntilClosed(timeout: 3)  // the socket is closed: the brain sees EOF
        session.clock.advance(by: .seconds(2))
        #expect(await session.peer.readLine(timeout: 0.1) == .eof)  // nothing sent after it
    }

    @Test func exactlyOneSecondOfSilenceIsALoss() async throws {
        let session = try await Self.session()
        session.clock.advance(by: .seconds(1))
        try await session.recorder.expectLostOnce(.heartbeatMissed)
    }

    @Test func beatsEveryHalfSecondForTenSecondsKeepTheSession() async throws {
        let session = try await Self.session()
        for _ in 0..<20 {
            session.clock.advance(by: .milliseconds(500))
            try await Self.beat(session)
        }
        try await Task.sleep(for: .milliseconds(50))
        #expect(session.recorder.lost.isEmpty)
        session.bridge.close()
    }

    @Test func otherBrainTrafficIsNotLiveness() async throws {
        let session = try await Self.session()
        for _ in 0..<4 {
            session.clock.advance(by: .milliseconds(300))
            session.peer.write(Fixture.line("overlay"))
            session.peer.write(Fixture.line("observe"))
        }
        try await session.recorder.expectLostOnce(.heartbeatMissed)
    }

    @Test func aBlockedConsumerDoesNotLookLikeASilentBrain() async throws {
        let session = try await Self.session()
        let held = DispatchSemaphore(value: 0)
        session.recorder.queue.async { held.wait() }  // the callback queue is stuck
        for _ in 0..<6 {
            session.clock.advance(by: .milliseconds(500))
            session.peer.write(Self.beat)
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(session.recorder.lost.isEmpty)
        held.signal()
        session.bridge.close()
    }

    @Test func aStalledBridgeQueueDrainsQueuedBeatsBeforeDeclaringLoss() async throws {
        let session = try await Self.session()
        let held = Self.block(session.bridge.queue)
        session.peer.write(Self.beat + Self.beat + Self.beat)  // waiting in the socket
        session.clock.advance(by: .milliseconds(1500))  // the watchdog wakes behind the block
        try await Task.sleep(for: .milliseconds(50))
        held.signal()
        try await Task.sleep(for: .milliseconds(100))
        #expect(session.recorder.lost.isEmpty)
        session.bridge.close()
    }

    @Test func aFloodingPeerWithoutHeartbeatsStillEndsAsHeartbeatMissed() async throws {
        let session = try await Self.session()
        let flooding = StopFlag()
        let peer = session.peer
        let line = Fixture.line("overlay")
        // A brain that keeps talking but never beats. The flood stays under `maxInFlightCallbacks` in
        // total, so the backlog guard can't end the session first: only the heartbeat path may fire.
        let total = Bridge.maxInFlightCallbacks - 56
        Thread.detachNewThread {
            let chunk = String(repeating: line, count: 5)
            var sent = 0
            while !flooding.isSet, sent + 5 <= total {
                peer.write(chunk)
                sent += 5
                usleep(1000)
            }
        }
        defer { flooding.set() }
        // Stall the bridge queue so data piles up, then let the watchdog wake behind the stall.
        let held = Self.block(session.bridge.queue)
        session.clock.advance(by: .milliseconds(1100))
        try await Task.sleep(for: .milliseconds(50))
        held.signal()
        try await eventually(5) { !session.recorder.lost.isEmpty }
        flooding.set()
        #expect(session.recorder.lost == [.heartbeatMissed])
        #expect(session.recorder.received.allSatisfy { $0.type != .heartbeat })  // nothing kept it alive
        #expect(Bridge.maxDrainReads > 0)
    }

    /// Blocks `queue` until the returned semaphore is signalled; returns once the block is running.
    static func block(_ queue: DispatchQueue) -> DispatchSemaphore {
        let held = DispatchSemaphore(value: 0)
        let blocked = DispatchSemaphore(value: 0)
        queue.async {
            blocked.signal()
            held.wait()
        }
        blocked.wait()
        return held
    }

    @Test func noWatchdogFiresAfterClose() async throws {
        let session = try await Self.session()
        session.bridge.close()
        try await session.recorder.expectLostOnce(.localClose)
        session.clock.advance(by: .seconds(5))
        try await Task.sleep(for: .milliseconds(50))
        #expect(session.recorder.lost == [.localClose])
    }
}
