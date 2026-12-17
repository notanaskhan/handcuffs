import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

/// No error, description, dump or callback carries the token, the ticket key or bytes from a line.
@Suite struct SecretTests {
    static let marker = "ZQXMARKERQXZ"

    static func texts(_ value: Any) -> [String] {
        var dumped = ""
        dump(value, to: &dumped)
        return [String(describing: value), String(reflecting: value), dumped]
    }

    static func expectClean(_ texts: [String]) {
        for text in texts {
            #expect(!text.contains(Fixture.tokenValue))
            #expect(!text.contains(Fixture.key))
            #expect(!text.contains(marker))
        }
    }

    @Test func errorsAfterRejectedAndBadLinesCarryNoSecrets() async throws {
        var collected: [String] = []
        for reply in [
            "{\"marker\":\"\(Self.marker)\"}\n", Fixture.helloErr("bad_token"),
            Fixture.line("hello").replacingOccurrences(of: "0.0.0", with: Self.marker),
        ] {
            let (fd, peer) = makeSocketPair()
            let bridge = Bridge(connectedFD: fd, options: Recorder().options(clock: FakeClock()))
            async let started: Void = bridge.start()
            _ = await peer.readLine()
            peer.write(reply)
            do {
                try await started
                Issue.record("start should fail")
            } catch {
                collected += Self.texts(error)
            }
            collected += Self.texts(bridge)
        }

        let session = try await Session.connected()
        for _ in 0..<16 { session.peer.write("{\"marker\":\"\(Self.marker)\",\"key\":\"\(Fixture.key)\"}\n") }
        try await eventually { !session.recorder.lost.isEmpty }
        collected += session.recorder.lost.flatMap { Self.texts($0) }
        collected += Self.texts(session.bridge)
        collected += Self.texts(Fixture.token)
        do {
            try session.bridge.send(.heartbeat(tsNs: 1, seq: 0, tap: nil))
        } catch {
            collected += Self.texts(error)
        }
        Self.expectClean(collected)
    }

    @Test func connectedBridgeAndKeyAccessorRedact() async throws {
        let session = try await Session.connected()
        let key = try #require(session.bridge.ticketKey())
        Self.expectClean(Self.texts(session.bridge) + Self.texts(key))
        #expect(key.withValue { $0 } == Fixture.key)
        session.bridge.close()
    }

    @Test func everyErrorDescriptionIsFixedText() {
        let all: [BridgeError] = [
            .missingToken, .badTokenFD, .badToken, .parentGone, .peerNotParent, .socketPathTooLong,
            .connectFailed(errno: 2),
            .connectTimeout, .closedBeforeHello, .helloRejected("bad_token"), .versionMismatch, .helloTimeout,
            .malformedReply, .unexpectedFirstMessage, .notConnected, .closed, .writeOverflow,
            .socketError(errno: 32), .wrongDirection, .encodeFailed,
        ]
        for error in all {
            #expect(!error.description.isEmpty)
        }
        Self.expectClean(all.map(\.description))
    }
}
