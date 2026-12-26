import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

/// F136: arm/disarm are brain → client, `arm_result` is client → brain; the hello trio is handshake-only.
@Suite struct ArmDirectionTests {
    @Test func wireDirectionsCoverEveryTypeAndMeetOnlyAtHeartbeat() {
        let all = Set(HCMessageType.allCases)
        // F053 v1.5 (+2), F102 v1.7 (+2), F185 v1.9 (+2), F191 v1.12 (+2), vision-core v1.15 (+6), cloud speech v1.23 (+3), live map v1.25 (+2)
        #expect(all.count == 40)
        #expect(HCMessageType.brainToClient.contains(.apps) && !HCMessageType.clientToBrain.contains(.apps))
        #expect(HCMessageType.clientToBrain.contains(.appsResult))
        #expect(!HCMessageType.brainToClient.contains(.appsResult))
        #expect(all.contains(.listen) && all.contains(.listenStatus))
        #expect(
            HCMessageType.brainToClient.contains(.listen)
                && HCMessageType.clientToBrain.contains(.listenStatus))
        #expect(
            !HCMessageType.clientToBrain.contains(.listen)
                && !HCMessageType.brainToClient.contains(.listenStatus))
        #expect(HCMessageType.clientToBrain.union(HCMessageType.brainToClient) == all)
        #expect(HCMessageType.clientToBrain.intersection(HCMessageType.brainToClient) == [.heartbeat])
        #expect(HCMessageType.handshake == [.hello, .helloOk, .helloErr])
        #expect(HCMessageType.brainToClient.isSuperset(of: [.arm, .disarm]))
        #expect(HCMessageType.clientToBrain.contains(.armResult))
    }

    @Test func bridgeFiltersAreTheWireSetsWithoutTheHandshake() {
        #expect(Bridge.clientToBrain == HCMessageType.clientToBrain.subtracting(HCMessageType.handshake))
        #expect(Bridge.brainToClient == HCMessageType.brainToClient.subtracting(HCMessageType.handshake))
        #expect(!Bridge.clientToBrain.contains(.arm) && !Bridge.clientToBrain.contains(.disarm))
        #expect(Bridge.clientToBrain.contains(.armResult) && !Bridge.brainToClient.contains(.armResult))
        #expect(Bridge.brainToClient.isSuperset(of: [.arm, .disarm]))
        #expect(Bridge.clientToBrain.union(Bridge.brainToClient).count == HCMessageType.allCases.count - 3)
    }

    @Test func clientOriginatedArmAndDisarmAreRefused() async throws {
        let session = try await Session.connected()
        for name in ["arm", "disarm", "hello"] {
            let message = try HCMessage.decode(line: Data(Fixture.line(name).utf8))
            #expect(throws: BridgeError.wrongDirection) { try session.bridge.send(message) }
        }
        session.bridge.close()
    }

    @Test func armResultReachesTheBrainAsOneCanonicalLine() async throws {
        let session = try await Session.connected()
        let message = HCMessage.armResult(tsNs: 5, replyTo: "msg_0006armx", refusal: .secureInput)
        try session.bridge.send(message)
        var got: HCMessage?
        while got == nil {
            guard let next = try await session.peer.readMessage() else { break }
            if next.type == .armResult { got = next }
        }
        let body = try #require(got).body
        #expect(
            body == .armResult(ArmResultBody(replyTo: "msg_0006armx", status: .refused, reason: .secureInput))
        )
        session.bridge.close()
    }

    @Test func armFactoryWithoutRefusalIsArmedWithANullReason() throws {
        let message = HCMessage.armResult(tsNs: 1, replyTo: "msg_0006armx", refusal: nil)
        #expect(message.agent == "agt_session")
        let line = String(decoding: try message.encodeCanonical(), as: UTF8.self)
        #expect(line.contains(#""body":{"reason":null,"reply_to":"msg_0006armx","status":"armed"}"#))
    }

    @Test func brainArmAndDisarmAreDelivered() async throws {
        let session = try await Session.connected()
        session.peer.write(Fixture.line("arm") + Fixture.line("disarm"))
        try await eventually { session.recorder.received.count == 2 }
        #expect(session.recorder.received.map(\.type) == [.arm, .disarm])
        session.bridge.close()
    }

    @Test(arguments: ["arm_result--armed", "hello_ok", "hello_err", "hello"])
    func brainArmResultAndHandshakeLinesAfterHelloOkAreBadLines(name: String) async throws {
        let session = try await Session.connected()
        session.peer.write(String(repeating: Fixture.line(name), count: 15) + Fixture.line("stopped"))
        try await eventually { session.recorder.received.count == 1 }
        #expect(session.recorder.received.map(\.type) == [.stopped])
        session.peer.write(String(repeating: Fixture.line(name), count: 16))
        try await session.recorder.expectLostOnce(.badLines)
    }

    @Test func helloCarriesTheLockstepMinorAndListsArmResult() async throws {
        #expect(ProtocolVersion.minor == 33)
        let (fd, peer) = makeSocketPair()
        let bridge = Bridge(connectedFD: fd, options: Recorder().options(clock: FakeClock()))
        async let started: Void = bridge.start()
        let hello = try #require(try await peer.readMessage())
        guard case .hello(let body) = hello.body else { throw TestTimeout() }
        #expect(body.minor == ProtocolVersion.minor)
        #expect(body.types.contains(.armResult))
        #expect(body.types.contains(.appsResult) && body.types.contains(.apps))  // F191: the peer gate (D4)
        peer.write(Fixture.helloOk())
        try await started
        bridge.close()
    }

    // F058 6, F102 7, F062 8, F185 9, F186 10, F063 11, F191 12, pointer-click 13, return-smart 14, vision-core 15,
    // vision-p2 16: others.
    @Test(arguments: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
    func helloOkWithAnotherMinorIsAVersionMismatch(minor: Int) async throws {
        let (fd, peer) = makeSocketPair()
        let bridge = Bridge(connectedFD: fd, options: Recorder().options(clock: FakeClock()))
        let task = Task { () -> BridgeError? in
            do throws(BridgeError) {
                try await bridge.start()
                return nil
            } catch {
                return error
            }
        }
        _ = await peer.readLine()
        peer.write(Fixture.helloOk().replacingOccurrences(of: #""minor":33"#, with: "\"minor\":\(minor)"))
        #expect(await task.value == .versionMismatch)
        #expect(bridge.ticketKey() == nil)
    }
}
