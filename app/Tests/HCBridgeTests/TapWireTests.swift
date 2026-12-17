import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

/// F035: the stop tap's health on the wire, with no schema change. `hello.capabilities` comes from the
/// session's provider when the hello is built; every heartbeat polls the `tap` provider again.
@Suite struct TapWireTests {
    /// Starts a bridge with the given providers and returns the decoded hello.
    static func hello(capabilities: [ClientCapability]) async throws -> (HelloBody, Bridge) {
        let (fd, peer) = makeSocketPair()
        var options = Recorder().options(clock: FakeClock())
        options.capabilities = { capabilities }
        let bridge = Bridge(connectedFD: fd, options: options)
        async let started: Void = bridge.start()
        guard case .line(let line) = await peer.readLine() else { throw TestTimeout() }
        let message = try HCMessage.decode(line: line)
        #expect(try message.encodeCanonical() == line)
        peer.write(Fixture.helloOk())
        try await started
        guard case .hello(let body) = message.body else { throw TestTimeout() }
        return (body, bridge)
    }

    @Test func helloCarriesTheStopTapCapabilityWhenTheProviderSaysSo() async throws {
        let (body, bridge) = try await Self.hello(capabilities: [.stopTap])
        #expect(body.capabilities == [.stopTap])
        bridge.close()
    }

    @Test func helloCarriesNoCapabilityWithoutATap() async throws {
        let (body, bridge) = try await Self.hello(capabilities: [])
        #expect(body.capabilities.isEmpty)
        bridge.close()
    }

    @Test func defaultsAreNoCapabilityAndAbsent() {
        let options = BridgeOptions(
            expectedPID: 1, token: Fixture.token, clock: FakeClock(), callbackQueue: .main,
            onMessage: { _ in }, onPeerLost: { _ in })
        #expect(options.capabilities().isEmpty)
        #expect(options.tap() == .absent)
        let handlers = SessionHandlers(onMessage: { _ in })
        #expect(handlers.capabilities().isEmpty)
        #expect(handlers.tap() == .absent)
    }

    @Test func sessionHandlersCarryTheirProvidersIntoTheOptions() {
        let handlers = SessionHandlers(
            onMessage: { _ in }, tap: { .unhealthy }, capabilities: { [.stopTap] })
        var options = BridgeOptions(
            expectedPID: 1, token: Fixture.token, clock: FakeClock(), callbackQueue: .main,
            onMessage: { _ in }, onPeerLost: { _ in })
        handlers.apply(to: &options)
        #expect(options.tap() == .unhealthy)
        #expect(options.capabilities() == [.stopTap])
    }

    final class Polls: @unchecked Sendable {
        private let lock = NSLock()
        private var states: [TapState]
        private(set) var count = 0
        init(_ states: [TapState]) { self.states = states }
        func next() -> TapState {
            lock.withLock {
                count += 1
                return states.count > 1 ? states.removeFirst() : states[0]
            }
        }
    }

    @Test func everyHeartbeatPollsTheTapAgain() async throws {
        let (fd, peer) = makeSocketPair()
        let clock = FakeClock()
        let polls = Polls([.ok, .unhealthy])
        var options = Recorder().options(clock: clock)
        options.tap = { polls.next() }
        let bridge = Bridge(connectedFD: fd, options: options)
        async let started: Void = bridge.start()
        _ = await peer.readLine()
        peer.write(Fixture.helloOk())
        try await started
        try await clock.waitForSleepers(1)
        clock.advance(by: .milliseconds(500))
        #expect(try await peer.readMessage()?.body == .heartbeat(HeartbeatBody(seq: 0, tap: .ok)))
        try await clock.waitForSleepers(1)
        clock.advance(by: .milliseconds(500))
        let second = try await peer.readMessage()
        #expect(second?.body == .heartbeat(HeartbeatBody(seq: 1, tap: .unhealthy)))
        let line = try #require(second).encodeCanonical()
        #expect(String(decoding: line, as: UTF8.self).contains("\"tap\":\"unhealthy\""))
        bridge.close()
    }
}
